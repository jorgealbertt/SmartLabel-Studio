"""Generate the Spanish beginner guide as a self-contained PDF using the Python standard library."""

from pathlib import Path
import textwrap

OUTPUT = Path(__file__).resolve().parents[1] / "GUIA_DE_USO.pdf"
PAGE_WIDTH, PAGE_HEIGHT = 595, 842
MARGIN = 48
LINE_HEIGHT = 15

CONTENT = [
    [
        ("title", "GUÍA DE USO"),
        ("subtitle", "Noxla Inventario | Manual para principiantes"),
        ("heading", "1. Antes de empezar"),
        ("body", "Necesitas Windows 10 u 11, conexión a internet y una cuenta de correo autorizada por el administrador. El administrador debe haber configurado el proyecto cloud y compartido contigo la URL del proyecto y la clave pública anon/publishable."),
        ("body", "La aplicación no puede sincronizar hasta que el servicio cloud esté configurado. No escribas ni compartas una clave llamada service_role: esa clave da acceso administrativo y no se debe usar en una computadora de usuario."),
        ("heading", "2. Instalar el programa"),
        ("step", "1. Abre el archivo NoxlaInventario-Setup-1.0.0.exe que te entregó el administrador."),
        ("step", "2. El instalador se configura para tu usuario y normalmente no necesita permisos administrativos. Confirma la instalación solo si recibiste el archivo de una fuente de confianza."),
        ("step", "3. Sigue las instrucciones del instalador y deja marcada la opción para crear un acceso directo si la deseas."),
        ("step", "4. Abre Noxla Inventario desde el escritorio o desde el menú Inicio."),
        ("body", "Si recibiste una carpeta con NoxlaInventario.exe en vez del instalador, abre el ejecutable dentro de esa carpeta. Pide al administrador el instalador cuando necesites una instalación estándar."),
        ("heading", "3. Primer acceso y configuración"),
        ("step", "1. En la primera apertura, escribe la URL HTTPS del proyecto Supabase y la clave pública anon/publishable entregadas por el administrador."),
        ("step", "2. Pulsa Guardar. Esos dos valores quedan guardados en este PC; no se guarda ninguna contraseña."),
        ("step", "3. Escribe el correo autorizado y pulsa Enviar código."),
        ("step", "4. Revisa tu correo, escribe el código OTP y pulsa Verificar código."),
        ("body", "Si todavía no tienes una cuenta, solicita acceso al administrador. La aplicación no crea cuentas nuevas."),
    ],
    [
        ("title", "TRABAJO DIARIO"),
        ("heading", "4. Cargar el inventario de Stellar"),
        ("step", "1. En Stellar, exporta el inventario en formato XML siguiendo el procedimiento de tu empresa. El programa importa productos activos y calcula el precio con impuestos."),
        ("step", "2. En Noxla Inventario, pulsa Cargar INVENTARIO.xml."),
        ("step", "3. Busca el archivo exportado, selecciónalo y pulsa Abrir."),
        ("step", "4. Lee el número de productos detectados. Comprueba que elegiste el archivo correcto."),
        ("step", "5. Pulsa Sí solamente si quieres reemplazar el catálogo compartido. Pulsa No para cancelar sin cambiarlo."),
        ("body", "La carga reemplaza el catálogo completo para todas las PC autorizadas. Antes de confirmar, verifica la fecha y el nombre del archivo. Un XML inválido, demasiado grande, con códigos repetidos o sin campos de código y descripción se rechazará."),
        ("heading", "5. Confirmar el cambio en otra PC"),
        ("step", "1. En la segunda PC, abre Noxla Inventario e inicia sesión con una cuenta autorizada."),
        ("step", "2. Espera hasta 15 segundos. El estado superior debe indicar Sincronizado y mostrar la hora de actualización."),
        ("step", "3. Busca un código o descripción que acabas de cargar y confirma que aparece."),
        ("body", "También puedes pulsar Actualizar ahora. Si aparece Sin conexión: se reintentará, comprueba internet y vuelve a intentar. La aplicación no afirma que el cambio se guardó si el servicio rechazó la carga."),
        ("heading", "6. Buscar productos y crear la cola"),
        ("step", "1. Escribe parte del código o nombre. La lista se filtra mientras escribes; borra el texto para ver todo el catálogo."),
        ("step", "2. Selecciona uno o varios productos en Inventario compartido. Mantén Ctrl mientras haces clic en las filas adicionales."),
        ("step", "3. Indica cuántas etiquetas quieres por producto y pulsa Agregar selección a la cola."),
        ("body", "En Cola de impresión puedes editar nombre, medida, código y precio; cambiar cantidades con los botones; quitar productos; o vaciar la cola. También permite añadir etiquetas manualmente."),
        ("heading", "7. Elegir diseño e imprimir"),
        ("step", "1. Elige Con precio, Para pared (sin precio) o Código de barras antes de imprimir."),
        ("step", "2. Pulsa Imprimir cola o Imprimir lote. Se abrirá una página de impresión local en el navegador."),
        ("step", "3. Revisa la vista previa y elige etiquetas o rollo de 57 × 40 mm y la impresora correcta."),
        ("step", "4. Pulsa Imprimir en el navegador. Si solo querías revisar, cierra la ventana sin imprimir."),
        ("body", "El modo de código crea etiquetas CODE128 sin depender de internet. El logo COISA viene incluido."),
    ],
    [
        ("title", "AYUDA Y SOLUCION DE PROBLEMAS"),
        ("heading", "8. Problemas frecuentes"),
        ("heading", "No puedo iniciar sesión"),
        ("body", "Comprueba que escribiste bien el correo, que recibiste el código y que no ha vencido. Si no tienes cuenta o el acceso fue rechazado, pide al administrador que confirme que la cuenta existe, está verificada y fue añadida a la lista de miembros."),
        ("heading", "La lista está vacía"),
        ("body", "Puede que todavía no se haya cargado un inventario. Pide al administrador que revise el estado en su PC y luego pulsa Actualizar ahora."),
        ("heading", "La otra PC no muestra el cambio"),
        ("body", "Espera 15 segundos y pulsa Actualizar ahora. Comprueba que ambas computadoras usan la misma URL de proyecto, que hay internet y que la carga terminó con el estado Inventario actualizado."),
        ("heading", "Aparece un error de cloud o permiso"),
        ("body", "Anota el mensaje y envíaselo al administrador. Puede indicar URL o clave pública incorrecta, cuenta sin autorización, política pendiente o falta de conexión. No intentes usar una clave service_role como solución."),
        ("heading", "El XML no se reconoce"),
        ("body", "Confirma que exportaste el XML de productos de Stellar y no otro informe. El archivo debe tener, para cada producto, un código (Codigo, SKU o equivalente) y un nombre/descripción. Solicita al administrador que revise el formato de exportación."),
        ("heading", "La impresión sale cortada o con otro tamaño"),
        ("body", "En la vista previa del navegador, elige etiquetas de 57 × 40 mm, revisa márgenes y escala, y confirma que seleccionaste la impresora correcta. Las opciones dependen del controlador de la impresora."),
        ("heading", "9. Uso seguro"),
        ("body", "No cargues XML de otra empresa ni compartas inventario con cuentas que no estén autorizadas. La carga reemplaza la versión compartida. Mantén Windows y el navegador actualizados. Cierra la aplicación cuando termines en una computadora compartida."),
        ("heading", "10. Contacto de soporte"),
        ("body", "Entrega al administrador el texto exacto del error, la hora aproximada y el nombre de la PC. No envíes contraseñas ni claves privadas."),
        ("heading", "11. Aplicación web local original"),
        ("body", "La aplicación web de index.html sigue disponible y no se reemplaza. Para actualizar su catálogo local, exporta el XML de Stellar y ejecuta actualizar_inventario.bat como antes. Esa actualización local es independiente del catálogo compartido en Supabase."),
        ("subtitle", "Noxla Inventario - Guía de inicio rápido para usuarios nuevos"),
    ],
]


def _wrapped_pages():
    pages = []
    for page_index, blocks in enumerate(CONTENT, start=1):
        lines = []
        for kind, text in blocks:
            width = 72 if kind in {"title", "subtitle", "heading"} else 88
            wrapped = textwrap.wrap(text, width=width) or [""]
            if kind in {"heading", "title"} and lines:
                lines.append(("", ""))
            for line_index, line in enumerate(wrapped):
                if kind == "step":
                    line = ("- " if line_index == 0 else "  ") + line
                lines.append((kind, line))
        lines.append(("footer", f"Pagina {page_index} de {len(CONTENT)}"))
        pages.append(lines)
    return pages


def _pdf_escape(text):
    return text.encode("cp1252", errors="replace").hex().upper()


def create_pdf():
    pages = _wrapped_pages()
    objects = [b"", b"<< /Type /Catalog /Pages 2 0 R >>"]
    page_ids = [4 + index * 2 for index in range(len(pages))]
    kids = " ".join(f"{page_id} 0 R" for page_id in page_ids)
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode())
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")

    for page_index, lines in enumerate(pages):
        page_id = page_ids[page_index]
        stream_id = page_id + 1
        commands = []
        y = PAGE_HEIGHT - 54
        for kind, text in lines:
            if kind == "title":
                size = 23
            elif kind == "subtitle":
                size = 10
            elif kind == "heading":
                size = 13
            elif kind == "footer":
                size = 9
                y = 34
            else:
                size = 10
            if kind == "title":
                y -= 4
            commands.append(f"BT /F1 {size} Tf 1 0 0 1 {MARGIN} {y} Tm <{_pdf_escape(text)}> Tj ET")
            y -= LINE_HEIGHT if kind != "title" else 31
        stream = ("\n".join(commands) + "\n").encode("ascii")
        page = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_WIDTH} {PAGE_HEIGHT}] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {stream_id} 0 R >>"
        ).encode()
        objects.extend((page, f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"endstream"))

    output = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for object_id, body in enumerate(objects[1:], start=1):
        offsets.append(len(output))
        output.extend(f"{object_id} 0 obj\n".encode())
        output.extend(body)
        output.extend(b"\nendobj\n")
    xref_offset = len(output)
    output.extend(f"xref\n0 {len(objects)}\n".encode())
    output.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        output.extend(f"{offset:010d} 00000 n \n".encode())
    output.extend(
        f"trailer\n<< /Size {len(objects)} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode()
    )
    OUTPUT.write_bytes(output)


if __name__ == "__main__":
    create_pdf()
    print(f"PDF creado: {OUTPUT}")
