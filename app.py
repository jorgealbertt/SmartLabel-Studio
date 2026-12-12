"""Noxla Inventario - Windows desktop inventory client."""

from __future__ import annotations

import html
import json
import os
import base64
import sys
import tempfile
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import uuid
import webbrowser
import xml.etree.ElementTree as ET
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from barcode import Code128
from barcode.errors import BarcodeError
from barcode.writer import SVGWriter
from defusedxml import ElementTree as SafeET
from defusedxml.common import DefusedXmlException

APP_NAME = "Noxla Inventario"
POLL_SECONDS = 15
MAX_XML_BYTES = 25 * 1024 * 1024
MAX_PRODUCTS = 50_000
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_CLOUD_BYTES = 12 * 1024 * 1024
CONFIG_DIR = Path(os.environ.get("APPDATA", Path.home())) / "NoxlaInventario"
CONFIG_FILE = CONFIG_DIR / "config.json"

FIELD_ALIASES = {
    "code": ("codigo", "codigodelproducto", "cod", "code", "sku", "referencia", "ref"),
    "name": ("descripcion", "description", "nombre", "name", "producto", "articulo"),
    "price": ("precio", "precio1", "price", "pvp", "precioventa", "preciounitario"),
    "quantity": ("cantidad", "quantity", "existencia", "stock", "unidades"),
    "category": ("categoria", "category", "familia", "marca", "grupo"),
    "size": ("medida", "size", "talla", "tamano"),
}


class InventoryError(ValueError):
    """Raised when an inventory file cannot be safely interpreted."""


class CloudError(RuntimeError):
    """Raised when the cloud service rejects or cannot complete a request."""


def _key(value: str) -> str:
    value = unicodedata.normalize("NFKD", value.strip().casefold())
    return "".join(char for char in value if not unicodedata.combining(char))


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].rsplit(":", 1)[-1]


def _clean(value: str | None, limit: int) -> str:
    value = " ".join((value or "").split())
    if len(value) > limit:
        raise InventoryError(f"Un campo supera el máximo permitido de {limit} caracteres.")
    return value


def _stellar_price(fields: dict[str, str], code: str) -> str:
    def decimal_field(name: str) -> Decimal:
        value = fields.get(name, "") or "0"
        try:
            amount = Decimal(value)
        except InvalidOperation as exc:
            raise InventoryError(f"Precio/impuesto inválido en el producto '{code}' ({name}).") from exc
        if not amount.is_finite() or amount < 0:
            raise InventoryError(f"Precio/impuesto fuera de rango en el producto '{code}' ({name}).")
        return amount

    base_price = decimal_field("precio1")
    tax_rate = sum(
        (decimal_field(name) for name in ("impuesto1", "impuesto2", "impuesto3")),
        Decimal("0"),
    )
    try:
        price = (base_price * (Decimal("1") + tax_rate / Decimal("100"))).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
    except InvalidOperation as exc:
        raise InventoryError(f"Precio/impuesto fuera de rango en el producto '{code}'.") from exc
    return f"{price:.2f}"


def _fields_from_element(element: ET.Element) -> dict[str, str]:
    fields: dict[str, str] = {}
    for child in list(element):
        value = "".join(child.itertext()).strip()
        if value:
            fields[_key(_local_name(child.tag))] = value
    return fields


def parse_inventory(path: str | Path) -> list[dict[str, str]]:
    """Parse product records without resolving DTDs/entities or accepting oversized files."""
    file_path = Path(path)
    with file_path.open("rb") as source:
        raw = source.read(MAX_XML_BYTES + 1)
    if len(raw) > MAX_XML_BYTES:
        raise InventoryError("El XML supera el límite de 25 MB.")
    try:
        root = SafeET.fromstring(
            raw,
            forbid_dtd=True,
            forbid_entities=True,
            forbid_external=True,
        )
    except DefusedXmlException as exc:
        raise InventoryError("El XML contiene declaraciones DTD/ENTITY no permitidas.") from exc
    except ET.ParseError as exc:
        raise InventoryError(f"El archivo no es un XML válido: {exc}") from exc

    products: list[dict[str, str]] = []
    seen_codes: set[str] = set()
    for element in root.iter():
        fields = _fields_from_element(element)
        is_stellar_record = _key(_local_name(element.tag)) == "registro"
        if is_stellar_record:
            code = fields.get("codigodelproducto", "")
            name = fields.get("descripcion", "")
            if not code or not name or fields.get("activo") == "0":
                continue
            price = _stellar_price(fields, code)
            size = ""
            quantity = fields.get("cantidad", fields.get("quantity", ""))
            category = fields.get("categoria", "")
        else:
            mapped = {
                field: next((fields[alias] for alias in aliases if fields.get(alias)), "")
                for field, aliases in FIELD_ALIASES.items()
            }
            if not mapped.get("code") or not mapped.get("name") or fields.get("activo") == "0":
                continue
            code = mapped["code"]
            name = mapped["name"]
            price = mapped.get("price", "")
            size = mapped.get("size", "")
            quantity = mapped.get("quantity", "")
            category = mapped.get("category", "")
        if not code or not name:
            continue
        product = {
            "code": _clean(code, 160),
            "name": _clean(name, 500),
            "price": _clean(price, 80),
            "quantity": _clean(quantity, 80),
            "category": _clean(category, 200),
            "size": _clean(size, 80),
        }
        code_key = product["code"].casefold()
        if code_key in seen_codes:
            raise InventoryError(f"El código '{product['code']}' está duplicado.")
        seen_codes.add(code_key)
        products.append(product)
        if len(products) > MAX_PRODUCTS:
            raise InventoryError("El XML supera el límite de 50.000 productos.")

    if not products:
        raise InventoryError(
            "No se encontraron productos reconocibles. Se requieren campos de código "
            "(por ejemplo Codigo/SKU) y descripción (Descripcion/Nombre)."
        )
    return products


class SupabaseClient:
    def __init__(
        self,
        project_url: str,
        anon_key: str,
        access_token: str,
        refresh_token: str,
        expires_in: int,
    ):
        self.base = project_url.rstrip("/")
        self.anon_key = anon_key
        self.access_token = access_token
        self.refresh_token = refresh_token
        self.expires_at = time.monotonic() + expires_in

    @staticmethod
    def _request(
        url: str,
        method: str,
        headers: dict[str, str],
        body: bytes | None = None,
    ) -> bytes:
        request = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                data = response.read(MAX_CLOUD_BYTES + 1)
        except urllib.error.HTTPError as exc:
            details = exc.read(2048).decode("utf-8", errors="replace")
            try:
                message = json.loads(details).get("message") or details
            except json.JSONDecodeError:
                message = details
            raise CloudError(f"Error del servicio cloud ({exc.code}): {message}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise CloudError(f"No se pudo conectar al servicio cloud: {exc}") from exc
        if len(data) > MAX_CLOUD_BYTES:
            raise CloudError("La respuesta cloud supera el límite de 10 MB.")
        return data

    @classmethod
    def send_email_otp(cls, project_url: str, anon_key: str, email: str) -> None:
        url = project_url.rstrip("/") + "/auth/v1/otp"
        headers = {"apikey": anon_key, "Content-Type": "application/json"}
        body = json.dumps({"email": email, "create_user": False}).encode("utf-8")
        cls._request(url, "POST", headers, body)

    @classmethod
    def login_with_email_otp(
        cls, project_url: str, anon_key: str, email: str, token: str
    ) -> "SupabaseClient":
        url = project_url.rstrip("/") + "/auth/v1/verify"
        headers = {"apikey": anon_key, "Content-Type": "application/json"}
        body = json.dumps({"type": "email", "email": email, "token": token}).encode("utf-8")
        try:
            payload = json.loads(cls._request(url, "POST", headers, body))
            token = payload["access_token"]
            refresh_token = payload["refresh_token"]
            expires_in = int(payload.get("expires_in", 3600))
        except (KeyError, json.JSONDecodeError) as exc:
            raise CloudError("La verificación no devolvió una sesión válida.") from exc
        client = cls(project_url, anon_key, token, refresh_token, expires_in)
        access = client._request(
            f"{client.base}/rest/v1/rpc/check_inventory_access",
            "POST",
            client._headers(),
            b"{}",
        )
        if access.strip() != b"true":
            raise CloudError("Esta cuenta no está autorizada para acceder al inventario.")
        return client

    def _headers(self) -> dict[str, str]:
        if time.monotonic() >= self.expires_at - 60:
            self._refresh_session()
        return {
            "apikey": self.anon_key,
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/json",
        }

    def _refresh_session(self) -> None:
        url = f"{self.base}/auth/v1/token?grant_type=refresh_token"
        headers = {"apikey": self.anon_key, "Content-Type": "application/json"}
        body = json.dumps({"refresh_token": self.refresh_token}).encode("utf-8")
        try:
            payload = json.loads(self._request(url, "POST", headers, body))
            self.access_token = payload["access_token"]
            self.refresh_token = payload["refresh_token"]
            self.expires_at = time.monotonic() + int(payload.get("expires_in", 3600))
        except (KeyError, json.JSONDecodeError) as exc:
            raise CloudError("La sesión cloud venció; cierra y vuelve a iniciar la aplicación.") from exc

    def snapshot(self) -> dict:
        query = urllib.parse.urlencode(
            {"id": "eq.catalog", "select": "id,version,items,updated_at,updated_by"}
        )
        url = f"{self.base}/rest/v1/inventory_catalog?{query}"
        payload = self._request(url, "GET", self._headers())
        try:
            rows = json.loads(payload)
        except json.JSONDecodeError as exc:
            raise CloudError("El servicio cloud devolvió datos que no son JSON válidos.") from exc
        if not rows:
            return {"version": None, "items": [], "updated_at": None}
        row = rows[0]
        if not isinstance(row.get("items"), list):
            raise CloudError("El catálogo cloud tiene un formato inesperado.")
        return row

    def replace_inventory(self, products: list[dict[str, str]]) -> None:
        body = json.dumps({"new_items": products}, ensure_ascii=False).encode("utf-8")
        if len(body) > MAX_UPLOAD_BYTES:
            raise CloudError("El inventario supera el límite de 10 MB para sincronizar.")
        url = f"{self.base}/rest/v1/rpc/replace_inventory"
        self._request(url, "POST", self._headers(), body)


def _load_config() -> dict[str, str]:
    try:
        data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"project_url": "", "anon_key": ""}
    except (OSError, json.JSONDecodeError) as exc:
        raise CloudError(f"No se pudo leer la configuración local: {exc}") from exc
    return {
        "project_url": str(data.get("project_url", "")),
        "anon_key": str(data.get("anon_key", "")),
    }


def _save_config(project_url: str, anon_key: str) -> None:
    project_url = project_url.strip().rstrip("/")
    anon_key = anon_key.strip()
    parsed_url = urllib.parse.urlsplit(project_url)
    if (
        parsed_url.scheme != "https"
        or parsed_url.hostname is None
        or not parsed_url.hostname.endswith(".supabase.co")
        or parsed_url.netloc.lower() != parsed_url.hostname.lower()
        or parsed_url.path not in ("", "/")
        or parsed_url.query
        or parsed_url.fragment
    ):
        raise ValueError("Usa la URL HTTPS del proyecto Supabase (dominio .supabase.co).")
    if not anon_key:
        raise ValueError("Escribe la clave pública anon/publishable del proyecto.")
    if anon_key.startswith("sb_secret_"):
        raise ValueError("No uses una clave secreta. La aplicación solo acepta la clave pública anon/publishable.")
    is_public_key = anon_key.startswith("sb_publishable_") and len(anon_key) > len("sb_publishable_")
    parts = anon_key.split(".")
    if not is_public_key and len(parts) == 3:
        try:
            claims = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)))
        except (ValueError, json.JSONDecodeError):
            claims = {}
        if isinstance(claims, dict) and claims.get("role") == "service_role":
            raise ValueError("No uses la clave service_role. Configura únicamente la clave pública.")
        is_public_key = isinstance(claims, dict) and claims.get("role") == "anon"
    if not is_public_key:
        raise ValueError("La clave no parece una clave pública anon/publishable de Supabase.")
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    temp = CONFIG_FILE.with_suffix(".tmp")
    temp.write_text(
        json.dumps({"project_url": project_url, "anon_key": anon_key}, indent=2),
        encoding="utf-8",
    )
    temp.replace(CONFIG_FILE)


def _resource_path(relative_path: str) -> Path:
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return root / relative_path


def _barcode_svg_data(code: str) -> str:
    if not code or any(ord(character) < 32 or ord(character) > 126 for character in code):
        raise ValueError("El código de barras requiere un código no vacío con caracteres ASCII imprimibles.")
    svg = Code128(code, writer=SVGWriter()).render(
        writer_options={
            "module_width": 0.22,
            "module_height": 12,
            "quiet_zone": 1,
            "font_size": 8,
            "text_distance": 1,
            "write_text": True,
            "background": "#ffffff",
            "foreground": "#000000",
        }
    )
    return base64.b64encode(svg).decode("ascii")


def _format_price(value: object) -> str:
    try:
        price = Decimal(str(value or "0"))
        if not price.is_finite() or price < 0:
            raise InvalidOperation
        return f"{price.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):.2f}"
    except InvalidOperation as exc:
        raise ValueError("El precio debe ser un número válido, positivo o cero.") from exc


def _label_document(
    products: list[dict[str, str | int]],
    mode: str = "precio",
    output_path: Path | None = None,
) -> Path:
    if mode not in {"precio", "pared", "barcode"}:
        raise ValueError("Selecciona un modo de etiqueta válido.")
    logo_path = _resource_path("logo-coisa.png")
    logo_data = base64.b64encode(logo_path.read_bytes()).decode("ascii")
    logo_css = f'url("data:image/png;base64,{logo_data}")'
    labels = []
    for item in products:
        name = html.escape(str(item.get("name", "")).upper())
        code = html.escape(str(item.get("code", "")))
        size = html.escape(str(item.get("size", "")).upper())
        price = _format_price(item.get("price", "0"))
        name_size = "20pt" if len(name) <= 15 else "16.5pt" if len(name) <= 26 else "14pt"
        size_section = f'<div class="size">MEDIDA: {size}</div>' if size else ""
        quantity = int(item.get("qty", 1))
        if quantity < 1:
            raise ValueError("La cantidad de etiquetas debe ser al menos 1.")
        for _ in range(quantity):
            if mode == "precio":
                content = f"""
<div class="logo"></div>
<div class="name" style="font-size:{name_size}">{name}</div>{size_section}
<div class="rule"></div><div class="bottom">
<div><small>CÓDIGO (COD)</small><strong class="code">{code}</strong></div>
<strong class="price">{price}$</strong></div>"""
            elif mode == "pared":
                content = f"""
<div class="logo"></div>
<div class="name" style="font-size:{name_size}">{name}</div>{size_section}
<div class="rule"></div><div class="wall-code"><small>CÓDIGO INTERNO (COD)</small>
<strong class="code">{code}</strong></div>"""
            else:
                barcode = _barcode_svg_data(str(item.get("code", "")))
                content = f"""
<div class="logo"></div>
<div class="name barcode-name" style="font-size:{name_size}">{name}</div>
<img class="barcode" alt="Código de barras {code}" src="data:image/svg+xml;base64,{barcode}">"""
            labels.append(f'<article class="label-card">{content}</article>')

    document = f"""<!doctype html><html lang="es"><meta charset="utf-8">
<title>Etiquetas COISA - Noxla Inventario</title>
<style>
:root {{ --logo: {logo_css}; }}
@page {{ size: 57mm 40mm; margin: 0; }}
* {{ box-sizing: border-box; }}
body {{ margin: 0; font: 10pt Arial, sans-serif; background: #e2e8f0; }}
.label-card {{ width: 57mm; height: 38.5mm; margin: 0; padding: .4mm 1.2mm;
background: white; overflow: hidden; display: flex; flex-direction: column;
align-items: center; justify-content: space-between; page-break-after: always;
break-after: page; page-break-inside: avoid; break-inside: avoid; }}
.label-card:last-child {{ page-break-after: auto; break-after: auto; }}
.logo {{ width: 95%; height: 4.8mm; flex: 0 0 4.8mm; background-image: var(--logo);
background-repeat: no-repeat; background-position: center; background-size: contain; }}
.name {{ width: 100%; text-align: center; font-weight: 900; line-height: 1.02;
max-height: 2.1em; overflow: hidden; text-transform: uppercase; }}
.size {{ font-size: 11pt; font-weight: 900; text-align: center; }}
.rule {{ width: 100%; border-top: 1px solid #0f172a; }}
.bottom {{ width: 100%; display: flex; align-items: flex-end; justify-content: space-between; gap: 1mm; }}
.bottom small, .wall-code small {{ display: block; font-size: 6pt; font-weight: 900; }}
.code {{ display: block; max-width: 39mm; font-size: 18pt; font-weight: 900; line-height: 1;
overflow: hidden; text-overflow: ellipsis; }}
.price {{ white-space: nowrap; font-size: 19pt; font-weight: 900; line-height: 1; }}
.wall-code {{ text-align: center; }}
.wall-code .code {{ font-size: 22pt; }}
.barcode-name {{ margin-top: .5mm; }}
.barcode {{ max-width: 98%; width: auto; height: 15mm; object-fit: contain; }}
@media screen {{ body {{ display: flex; flex-wrap: wrap; gap: 8px; padding: 12px; }}
.label-card {{ box-shadow: 0 1px 5px #64748b; }} }}
@media print {{ html, body {{ width: 57mm; margin: 0; background: white; }}
.label-card {{ margin: 0; box-shadow: none; }} }}
</style><main>""" + "".join(labels) + "</main></html>"
    path = output_path or Path(tempfile.gettempdir()) / f"noxla-etiquetas-{uuid.uuid4().hex}.html"
    path.write_text(document, encoding="utf-8")
    return path


class InventoryApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title(APP_NAME)
        self.root.geometry("1120x760")
        self.root.minsize(900, 650)
        self.products: list[dict[str, str]] = []
        self.queue: list[dict[str, str | int]] = []
        self.cloud: SupabaseClient | None = None
        self.version: str | None = None
        self.syncing = threading.Lock()
        self.last_updated = ""
        self.status = tk.StringVar(value="Sin conexión")
        self.search = tk.StringVar()
        self.label_mode = tk.StringVar(value="precio")
        self.add_quantity = tk.StringVar(value="1")
        self.manual_name = tk.StringVar()
        self.manual_size = tk.StringVar()
        self.manual_code = tk.StringVar()
        self.manual_price = tk.StringVar(value="0.00")
        self.manual_quantity = tk.StringVar(value="1")
        self.logo_image: tk.PhotoImage | None = None
        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self._close)
        if not self._connect():
            self.root.after(100, self._close)
            return
        self.root.after(100, self._refresh_cloud)
        self.root.after(POLL_SECONDS * 1000, self._poll)

    def _build_ui(self) -> None:
        outer = ttk.Frame(self.root, padding=12)
        outer.pack(fill="both", expand=True)
        header = ttk.Frame(outer)
        header.pack(fill="x")
        ttk.Label(header, text=APP_NAME, font=("Segoe UI", 19, "bold")).pack(side="left")
        self.logo_image = tk.PhotoImage(file=str(_resource_path("logo-coisa.png")))
        ttk.Label(header, image=self.logo_image).pack(side="right", padx=(12, 0))
        ttk.Label(header, textvariable=self.status).pack(side="right")
        controls = ttk.Frame(outer, padding=(0, 12, 0, 8))
        controls.pack(fill="x")
        ttk.Button(controls, text="Cargar INVENTARIO.xml", command=self._import_xml).pack(side="left")
        ttk.Button(controls, text="Actualizar ahora", command=self._refresh_cloud).pack(side="left", padx=8)
        ttk.Button(controls, text="Imprimir cola", command=self._print_labels).pack(side="left")
        self.search.trace_add("write", lambda *_: self._render())
        ttk.Button(controls, text="Configuración", command=self._configure).pack(side="right")

        search_row = ttk.Frame(outer, padding=(0, 0, 0, 6))
        search_row.pack(fill="x")
        ttk.Label(search_row, text="Buscar producto:").pack(side="left")
        entry = ttk.Entry(search_row, textvariable=self.search, width=38)
        entry.pack(side="left", padx=6)
        ttk.Label(search_row, text="Unidades por producto:").pack(side="left", padx=(12, 4))
        ttk.Spinbox(search_row, from_=1, to=999, width=5, textvariable=self.add_quantity).pack(side="left")
        ttk.Button(
            search_row,
            text="Agregar selección a la cola",
            command=self._add_selected_to_queue,
        ).pack(side="left", padx=8)

        mode_row = ttk.LabelFrame(outer, text="Modo de etiqueta", padding=(8, 4))
        mode_row.pack(fill="x", pady=(0, 8))
        for label, value in (
            ("Con precio", "precio"),
            ("Para pared (sin precio)", "pared"),
            ("Código de barras", "barcode"),
        ):
            ttk.Radiobutton(
                mode_row,
                text=label,
                value=value,
                variable=self.label_mode,
            ).pack(side="left", padx=(2, 14))

        self.tabs = ttk.Notebook(outer)
        self.tabs.pack(fill="both", expand=True)
        inventory_tab = ttk.Frame(self.tabs, padding=6)
        queue_tab = ttk.Frame(self.tabs, padding=6)
        self.tabs.add(inventory_tab, text="Inventario compartido")
        self.tabs.add(queue_tab, text="Cola de impresión")

        self.tree = ttk.Treeview(
            inventory_tab,
            columns=("code", "name", "size", "price", "quantity", "category"),
            show="headings",
            selectmode="extended",
        )
        for column, title, width in (
            ("code", "Código", 130),
            ("name", "Descripción", 340),
            ("size", "Medida", 90),
            ("price", "Precio", 90),
            ("quantity", "Existencia", 90),
            ("category", "Categoría", 130),
        ):
            self.tree.heading(column, text=title)
            self.tree.column(column, width=width, anchor="w")
        inventory_scroll = ttk.Scrollbar(inventory_tab, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=inventory_scroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        inventory_scroll.pack(side="right", fill="y")

        queue_header = ttk.Frame(queue_tab)
        queue_header.pack(fill="x", pady=(0, 6))
        ttk.Label(queue_header, text="Etiquetas en la cola:").pack(side="left")
        self.queue_count = tk.StringVar(value="0")
        ttk.Label(queue_header, textvariable=self.queue_count, font=("Segoe UI", 10, "bold")).pack(
            side="left", padx=4
        )
        ttk.Button(queue_header, text="Vaciar cola", command=self._clear_queue).pack(side="right")
        ttk.Button(queue_header, text="Imprimir lote", command=self._print_labels).pack(
            side="right", padx=6
        )
        self.queue_tree = ttk.Treeview(
            queue_tab,
            columns=("name", "size", "code", "price", "qty"),
            show="headings",
            selectmode="extended",
            height=5,
        )
        for column, title, width in (
            ("name", "Modelo / nombre", 300),
            ("size", "Medida", 100),
            ("code", "Código", 140),
            ("price", "Precio", 90),
            ("qty", "Etiquetas", 80),
        ):
            self.queue_tree.heading(column, text=title)
            self.queue_tree.column(column, width=width, anchor="w")
        queue_scroll = ttk.Scrollbar(queue_tab, orient="vertical", command=self.queue_tree.yview)
        self.queue_tree.configure(yscrollcommand=queue_scroll.set)
        self.queue_tree.pack(side="left", fill="both", expand=True)
        queue_scroll.pack(side="right", fill="y")
        self.queue_tree.bind("<<TreeviewSelect>>", self._load_queue_selection)

        queue_actions = ttk.Frame(queue_tab, padding=(0, 6, 0, 8))
        queue_actions.pack(fill="x")
        ttk.Button(queue_actions, text="− 1 etiqueta", command=lambda: self._change_queue_qty(-1)).pack(
            side="left"
        )
        ttk.Button(queue_actions, text="+ 1 etiqueta", command=lambda: self._change_queue_qty(1)).pack(
            side="left", padx=4
        )
        ttk.Button(queue_actions, text="Eliminar seleccionada", command=self._remove_queue_items).pack(
            side="left", padx=4
        )

        edit_frame = ttk.LabelFrame(queue_tab, text="Agregar manualmente o editar selección", padding=8)
        edit_frame.pack(fill="x")
        for column, (label, variable, width) in enumerate(
            (
                ("Modelo / nombre", self.manual_name, 30),
                ("Medida", self.manual_size, 12),
                ("Código", self.manual_code, 16),
                ("Precio", self.manual_price, 10),
                ("Cantidad", self.manual_quantity, 7),
            )
        ):
            cell = ttk.Frame(edit_frame)
            cell.grid(row=0, column=column, sticky="ew", padx=3)
            ttk.Label(cell, text=label).pack(anchor="w")
            ttk.Entry(cell, textvariable=variable, width=width).pack(fill="x")
            edit_frame.columnconfigure(column, weight=1)
        ttk.Button(
            edit_frame,
            text="Agregar manualmente",
            command=self._add_manual_to_queue,
        ).grid(row=1, column=0, columnspan=2, sticky="ew", padx=3, pady=(8, 0))
        ttk.Button(
            edit_frame,
            text="Aplicar cambios a seleccionada",
            command=self._apply_queue_edits,
        ).grid(row=1, column=2, columnspan=3, sticky="ew", padx=3, pady=(8, 0))

        ttk.Label(
            outer,
            text="Los cambios se consultan automáticamente cada 15 segundos. "
            "Solo se sincroniza un archivo después de confirmar la carga.",
            wraplength=950,
        ).pack(anchor="w", pady=(6, 0))

    def _connect(self) -> bool:
        try:
            config = _load_config()
        except CloudError as exc:
            messagebox.showerror(APP_NAME, str(exc))
            return False
        if not config["project_url"] or not config["anon_key"]:
            if not self._configure():
                return False
            config = _load_config()
        return self._login(config)

    def _configure(self) -> bool:
        dialog = tk.Toplevel(self.root)
        dialog.title("Conectar proyecto cloud")
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.resizable(False, False)
        current = _load_config()
        result = {"saved": False}
        frame = ttk.Frame(dialog, padding=16)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="URL del proyecto Supabase").grid(row=0, column=0, sticky="w")
        url = ttk.Entry(frame, width=58)
        url.grid(row=1, column=0, sticky="ew", pady=(3, 12))
        url.insert(0, current["project_url"])
        ttk.Label(frame, text="Clave pública anon/publishable (no uses service_role)").grid(
            row=2, column=0, sticky="w"
        )
        key = ttk.Entry(frame, width=58, show="•")
        key.grid(row=3, column=0, sticky="ew", pady=(3, 12))
        key.insert(0, current["anon_key"])
        ttk.Label(
            frame,
            text="La URL y la clave pública se guardan en este PC. La contraseña no se guarda.",
            wraplength=430,
        ).grid(row=4, column=0, sticky="w")

        def save() -> None:
            try:
                _save_config(url.get(), key.get())
            except (OSError, ValueError) as exc:
                messagebox.showerror(APP_NAME, str(exc), parent=dialog)
                return
            result["saved"] = True
            dialog.destroy()
            if self.cloud is not None:
                messagebox.showinfo(
                    APP_NAME,
                    "Configuración guardada. Cierra y vuelve a abrir el programa para conectarte al nuevo proyecto.",
                    parent=self.root,
                )

        buttons = ttk.Frame(frame)
        buttons.grid(row=5, column=0, sticky="e", pady=(14, 0))
        ttk.Button(buttons, text="Cancelar", command=dialog.destroy).pack(side="right", padx=(8, 0))
        ttk.Button(buttons, text="Guardar", command=save).pack(side="right")
        dialog.wait_window()
        return result["saved"]

    def _login(self, config: dict[str, str]) -> bool:
        dialog = tk.Toplevel(self.root)
        dialog.title("Iniciar sesión")
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.resizable(False, False)
        result: dict[str, SupabaseClient | None] = {"client": None}
        frame = ttk.Frame(dialog, padding=18)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Correo autorizado").grid(row=0, column=0, sticky="w")
        email = ttk.Entry(frame, width=42)
        email.grid(row=1, column=0, pady=(4, 12))
        ttk.Label(frame, text="Código enviado a tu correo").grid(row=2, column=0, sticky="w")
        code = ttk.Entry(frame, width=42)
        code.grid(row=3, column=0, pady=(4, 12))
        ttk.Label(
            frame,
            text="Solicita acceso al administrador si tu correo todavía no está autorizado.",
            wraplength=320,
        ).grid(row=4, column=0, sticky="w")

        def send_code() -> None:
            address = email.get().strip()
            if not address:
                messagebox.showerror(APP_NAME, "Escribe tu correo autorizado.", parent=dialog)
                return
            try:
                SupabaseClient.send_email_otp(config["project_url"], config["anon_key"], address)
            except CloudError as exc:
                messagebox.showerror("No se pudo enviar el código", str(exc), parent=dialog)
                return
            code.focus_set()
            messagebox.showinfo(
                APP_NAME,
                "Revisa tu correo e introduce el código de verificación.",
                parent=dialog,
            )

        def submit() -> None:
            address = email.get().strip()
            try:
                client = SupabaseClient.login_with_email_otp(
                    config["project_url"], config["anon_key"], address, code.get().strip()
                )
            except CloudError as exc:
                messagebox.showerror("No se pudo verificar el código", str(exc), parent=dialog)
                return
            result["client"] = client
            dialog.destroy()

        buttons = ttk.Frame(frame)
        buttons.grid(row=5, column=0, sticky="e", pady=(14, 0))
        ttk.Button(buttons, text="Salir", command=dialog.destroy).pack(side="right", padx=(8, 0))
        ttk.Button(buttons, text="Verificar código", command=submit).pack(side="right", padx=(8, 0))
        ttk.Button(buttons, text="Enviar código", command=send_code).pack(side="right")
        email.bind("<Return>", lambda *_: send_code())
        code.bind("<Return>", lambda *_: submit())
        dialog.wait_window()
        self.cloud = result["client"]
        return self.cloud is not None

    def _import_xml(self) -> None:
        path = filedialog.askopenfilename(
            title="Selecciona el archivo XML exportado por Stellar",
            filetypes=(("Archivos XML", "*.xml"), ("Todos los archivos", "*.*")),
        )
        if not path:
            return
        try:
            products = parse_inventory(path)
        except (OSError, InventoryError) as exc:
            messagebox.showerror("No se pudo leer el inventario", str(exc), parent=self.root)
            return
        confirm = messagebox.askyesno(
            "Confirmar actualización",
            f"Archivo: {Path(path).name}\nProductos encontrados: {len(products):,}.\n\n"
            "Al confirmar, el catálogo cloud compartido se reemplazará por completo. "
            "Las demás PC lo verán en aproximadamente 15 segundos.\n\n"
            "¿Validaste que seleccionaste el archivo correcto?",
            icon="warning",
            parent=self.root,
        )
        if not confirm:
            return
        self.status.set("Subiendo catálogo…")
        self._run_cloud_task(lambda: self.cloud.replace_inventory(products), "Inventario actualizado")

    def _run_cloud_task(self, action, success: str) -> None:
        if self.syncing.locked():
            messagebox.showinfo(APP_NAME, "Ya hay una sincronización en curso.", parent=self.root)
            return

        def work() -> None:
            with self.syncing:
                try:
                    action()
                    result = (True, success)
                except CloudError as exc:
                    result = (False, str(exc))
            self.root.after(0, lambda: self._cloud_result(*result))

        threading.Thread(target=work, daemon=True).start()

    def _cloud_result(self, ok: bool, message: str) -> None:
        if ok:
            self.status.set(message)
            self._refresh_cloud()
        else:
            self.status.set("Error de sincronización")
            messagebox.showerror(APP_NAME, message, parent=self.root)

    def _refresh_cloud(self) -> None:
        if self.cloud is None or self.syncing.locked():
            return

        def work() -> None:
            with self.syncing:
                try:
                    snapshot = self.cloud.snapshot()
                    result = (True, snapshot)
                except CloudError as exc:
                    result = (False, str(exc))
            self.root.after(0, lambda: self._apply_snapshot(*result))

        threading.Thread(target=work, daemon=True).start()

    def _apply_snapshot(self, ok: bool, data) -> None:
        if not ok:
            self.status.set(f"Error cloud: {data}")
            return
        new_version = data.get("version")
        if new_version != self.version:
            self.version = new_version
            self.products = data.get("items", [])
            self.last_updated = data.get("updated_at") or ""
            self._render()
        if new_version is None:
            self.status.set("Conectado · el catálogo aún está vacío")
        else:
            self.status.set(f"Sincronizado · actualización {self.last_updated}")

    def _poll(self) -> None:
        if self.root.winfo_exists():
            self._refresh_cloud()
            self.root.after(POLL_SECONDS * 1000, self._poll)

    def _render(self) -> None:
        query = _key(self.search.get())
        for row in self.tree.get_children():
            self.tree.delete(row)
        for index, item in enumerate(self.products):
            values = tuple(
                str(item.get(key, ""))
                for key in ("code", "name", "size", "price", "quantity", "category")
            )
            if query and query not in _key(" ".join(values)):
                continue
            self.tree.insert("", "end", iid=str(index), values=values)

    def _render_queue(self) -> None:
        for row in self.queue_tree.get_children():
            self.queue_tree.delete(row)
        total = 0
        for index, item in enumerate(self.queue):
            quantity = int(item["qty"])
            total += quantity
            self.queue_tree.insert(
                "",
                "end",
                iid=str(index),
                values=(
                    item["name"],
                    item["size"],
                    item["code"],
                    item["price"],
                    quantity,
                ),
            )
        self.queue_count.set(str(total))

    def _read_quantity(self, value: str) -> int:
        try:
            quantity = int(value)
        except ValueError as exc:
            raise ValueError("La cantidad debe ser un número entero entre 1 y 999.") from exc
        if quantity < 1 or quantity > 999:
            raise ValueError("La cantidad debe estar entre 1 y 999.")
        return quantity

    def _queue_item(self, item: dict[str, str], quantity: int) -> dict[str, str | int]:
        name = str(item.get("name") or "").strip()
        code = str(item.get("code") or item.get("codigo") or "").strip()
        if not name or not code:
            raise ValueError("Cada etiqueta necesita un nombre y un código.")
        return {
            "name": name.upper(),
            "size": str(item.get("size") or "").strip().upper(),
            "code": code,
            "price": _format_price(item.get("price", "0")),
            "qty": quantity,
        }

    def _add_selected_to_queue(self) -> None:
        selected = self.tree.selection()
        if not selected:
            messagebox.showinfo(APP_NAME, "Selecciona uno o más productos del inventario.", parent=self.root)
            return
        try:
            quantity = self._read_quantity(self.add_quantity.get())
            additions = [
                self._queue_item(self.products[int(row)], quantity)
                for row in selected
            ]
        except (ValueError, KeyError) as exc:
            messagebox.showerror(APP_NAME, str(exc), parent=self.root)
            return
        self.queue.extend(additions)
        self._render_queue()
        self.tabs.select(1)

    def _add_manual_to_queue(self) -> None:
        try:
            item = self._queue_item(
                {
                    "name": self.manual_name.get(),
                    "size": self.manual_size.get(),
                    "code": self.manual_code.get(),
                    "price": self.manual_price.get(),
                },
                self._read_quantity(self.manual_quantity.get()),
            )
        except ValueError as exc:
            messagebox.showerror(APP_NAME, str(exc), parent=self.root)
            return
        self.queue.append(item)
        self._render_queue()

    def _load_queue_selection(self, _event=None) -> None:
        selected = self.queue_tree.selection()
        if not selected:
            return
        item = self.queue[int(selected[0])]
        self.manual_name.set(str(item["name"]))
        self.manual_size.set(str(item["size"]))
        self.manual_code.set(str(item["code"]))
        self.manual_price.set(str(item["price"]))
        self.manual_quantity.set(str(item["qty"]))

    def _apply_queue_edits(self) -> None:
        selected = self.queue_tree.selection()
        if not selected:
            messagebox.showinfo(APP_NAME, "Selecciona uno o más productos de la cola para editarlos.", parent=self.root)
            return
        try:
            price = _format_price(self.manual_price.get())
        except ValueError as exc:
            messagebox.showerror(APP_NAME, str(exc), parent=self.root)
            return
        name = self.manual_name.get().strip().upper()
        code = self.manual_code.get().strip()
        if not name or not code:
            messagebox.showerror(APP_NAME, "El nombre y el código no pueden quedar vacíos.", parent=self.root)
            return
        for row in selected:
            item = self.queue[int(row)]
            item["name"] = name
            item["size"] = self.manual_size.get().strip().upper()
            item["code"] = code
            item["price"] = price
        self._render_queue()

    def _change_queue_qty(self, change: int) -> None:
        selected = self.queue_tree.selection()
        if not selected:
            messagebox.showinfo(APP_NAME, "Selecciona uno o más productos de la cola.", parent=self.root)
            return
        for row in selected:
            item = self.queue[int(row)]
            item["qty"] = max(1, min(999, int(item["qty"]) + change))
        self._render_queue()

    def _remove_queue_items(self) -> None:
        selected = sorted((int(row) for row in self.queue_tree.selection()), reverse=True)
        for index in selected:
            self.queue.pop(index)
        self._render_queue()

    def _clear_queue(self) -> None:
        self.queue.clear()
        self._render_queue()

    def _print_labels(self) -> None:
        if not self.queue:
            messagebox.showinfo(APP_NAME, "La cola está vacía. Agrega productos antes de imprimir.", parent=self.root)
            return
        try:
            path = _label_document(self.queue, self.label_mode.get())
        except (OSError, ValueError, BarcodeError) as exc:
            messagebox.showerror("No se pudieron generar las etiquetas", str(exc), parent=self.root)
            return
        webbrowser.open(path.resolve().as_uri())
        self.status.set("Etiquetas abiertas para imprimir")

    def _close(self) -> None:
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    InventoryApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
