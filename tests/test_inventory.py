import base64
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import (
    CloudError,
    InventoryError,
    SupabaseClient,
    _label_document,
    _save_config,
    parse_inventory,
)


SYNTHETIC_XML = """<?xml version="1.0" encoding="UTF-8"?>
<ReporteStellar>
  <Registro><CodigoDelProducto>000001</CodigoDelProducto><Descripcion>Artículo sintético</Descripcion><Precio1>12.67</Precio1><Impuesto1>16</Impuesto1><Activo>1</Activo></Registro>
  <Registro><CodigoDelProducto>000002</CodigoDelProducto><Descripcion>Producto inactivo</Descripcion><Precio1>5</Precio1><Activo>0</Activo></Registro>
</ReporteStellar>
"""


class ParseInventoryTests(unittest.TestCase):
    def test_imports_stellar_records_and_calculates_tax_without_losing_leading_zeroes(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "synthetic.xml"
            path.write_text(SYNTHETIC_XML, encoding="utf-8")

            products = parse_inventory(path)

        self.assertEqual(len(products), 1)
        self.assertEqual(products[0]["code"], "000001")
        self.assertEqual(products[0]["price"], "14.70")
        self.assertNotIn("Producto inactivo", [product["name"] for product in products])

    def test_rejects_duplicate_codes_case_insensitively(self):
        xml = (
            "<Root><Producto><Codigo>DEMO</Codigo><Nombre>Uno</Nombre></Producto>"
            "<Producto><Codigo>demo</Codigo><Nombre>Dos</Nombre></Producto></Root>"
        )
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "synthetic.xml"
            path.write_text(xml, encoding="utf-8")

            with self.assertRaisesRegex(InventoryError, "duplicado"):
                parse_inventory(path)

    def test_rejects_dtd_and_entity_declarations(self):
        xml = '<!DOCTYPE x [<!ENTITY x "blocked">]><Root/>'
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "synthetic.xml"
            path.write_text(xml, encoding="utf-8")

            with self.assertRaisesRegex(InventoryError, "DTD/ENTITY"):
                parse_inventory(path)


class CloudAccessTests(unittest.TestCase):
    def test_accepts_supported_public_key_formats_for_supabase(self):
        anon_claims = base64.urlsafe_b64encode(
            json.dumps({"role": "anon"}).encode("utf-8")
        ).decode("ascii").rstrip("=")
        keys = ("sb_publishable_synthetic", f"header.{anon_claims}.signature")
        for key in keys:
            with self.subTest(key_type=key.split(".", 1)[0]):
                with tempfile.TemporaryDirectory() as folder:
                    config = Path(folder) / "config.json"
                    with patch("app.CONFIG_FILE", config), patch("app.CONFIG_DIR", Path(folder)):
                        _save_config("https://demo.supabase.co", key)
                    self.assertTrue(config.exists())

    def test_refuses_a_non_supabase_url_without_saving_config(self):
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / "config.json"
            with patch("app.CONFIG_FILE", config), patch("app.CONFIG_DIR", Path(folder)):
                with self.assertRaisesRegex(ValueError, "dominio .supabase.co"):
                    _save_config("https://github.com/example/repo", "sb_publishable_demo")
            self.assertFalse(config.exists())

    def test_refuses_an_unrecognized_public_key(self):
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / "config.json"
            with patch("app.CONFIG_FILE", config), patch("app.CONFIG_DIR", Path(folder)):
                with self.assertRaisesRegex(ValueError, "clave pública"):
                    _save_config("https://demo.supabase.co", "not-a-public-key")
            self.assertFalse(config.exists())

    def test_refuses_a_service_role_key_without_saving_it(self):
        claims = base64.urlsafe_b64encode(
            json.dumps({"role": "service_role"}).encode("utf-8")
        ).decode("ascii").rstrip("=")
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / "config.json"
            with patch("app.CONFIG_FILE", config), patch("app.CONFIG_DIR", Path(folder)):
                with self.assertRaisesRegex(ValueError, "service_role"):
                    _save_config("https://demo.supabase.co", f"header.{claims}.signature")
            self.assertFalse(config.exists())

    def test_email_otp_does_not_create_public_accounts(self):
        with patch("app.SupabaseClient._request", return_value=b"{}") as request:
            SupabaseClient.send_email_otp(
                "https://demo.supabase.co", "public-key", "user@example.com"
            )

        self.assertIn("/auth/v1/otp", request.call_args.args[0])
        self.assertEqual(
            json.loads(request.call_args.args[3]),
            {"email": "user@example.com", "create_user": False},
        )

    def test_otp_login_refuses_accounts_without_inventory_membership(self):
        auth_response = b'{"access_token":"session-token","refresh_token":"refresh-token"}'
        with patch("app.SupabaseClient._request", side_effect=[auth_response, b"false"]) as request:
            with self.assertRaisesRegex(CloudError, "no está autorizada"):
                SupabaseClient.login_with_email_otp(
                    "https://demo.supabase.co",
                    "public-key",
                    "user@example.com",
                    "123456",
                )
        verify_request = request.call_args_list[0]
        self.assertIn("/auth/v1/verify", verify_request.args[0])
        self.assertEqual(
            json.loads(verify_request.args[3]),
            {"type": "email", "email": "user@example.com", "token": "123456"},
        )

    def test_catalog_upload_uses_the_authorized_rpc(self):
        client = SupabaseClient(
            "https://demo.supabase.co", "public-key", "session-token", "refresh-token", 3600
        )
        products = [{"code": "DEMO-1", "name": "Synthetic item"}]
        with patch.object(client, "_request", return_value=b"{}") as request:
            client.replace_inventory(products)

        self.assertIn("/rest/v1/rpc/replace_inventory", request.call_args.args[0])
        self.assertEqual(json.loads(request.call_args.args[3]), {"new_items": products})


class LabelTests(unittest.TestCase):
    def test_print_modes_use_existing_logo_and_label_quantity(self):
        product = {
            "code": "DEMO-1",
            "name": "Artículo sintético",
            "size": "M",
            "price": "12.50",
            "qty": 2,
        }
        with tempfile.TemporaryDirectory() as folder:
            price_path = Path(folder) / "price.html"
            barcode_path = Path(folder) / "barcode.html"
            _label_document([product], "precio", price_path)
            _label_document([product], "barcode", barcode_path)
            price_html = price_path.read_text(encoding="utf-8")
            barcode_html = barcode_path.read_text(encoding="utf-8")

        self.assertEqual(price_html.count('<article class="label-card">'), 2)
        self.assertIn("12.50$", price_html)
        self.assertIn("data:image/png;base64,", price_html)
        self.assertEqual(barcode_html.count('<article class="label-card">'), 2)
        self.assertIn("data:image/svg+xml;base64,", barcode_html)


if __name__ == "__main__":
    unittest.main()
