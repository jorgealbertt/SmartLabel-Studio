# NOXLA — Cliente de escritorio

Aplicación Windows para cargar un inventario exportado desde Stellar a un catálogo compartido en Supabase, buscar productos y preparar etiquetas de precio, pared o código de barras. Las demás PC autorizadas reciben cambios automáticamente cada 15 segundos.

Este repositorio publica el código de la aplicación. **No contiene el inventario comercial, `catalogo_db.js`, ni archivos XML.** El XML se valida y procesa localmente; solo se transmite a Supabase después de confirmar el reemplazo completo del catálogo.

## Preparar Supabase

El propietario del proyecto debe completar una configuración inicial:

1. Crear o seleccionar un proyecto Supabase y obtener la URL HTTPS y la clave pública `anon`/`publishable` desde **Project Settings → API**. No usar ni publicar `service_role`.
2. En **Authentication → Providers → Email**, desactivar los registros públicos y habilitar códigos OTP por correo. Configurar el envío de correo y una plantilla que muestre `{{ .Token }}`. La aplicación no crea cuentas.
3. Ejecutar [`supabase/migrations/202612120001_inventory_catalog.sql`](supabase/migrations/202612120001_inventory_catalog.sql) desde **SQL Editor**.
4. Autorizar cada cuenta existente:

   ```sql
   insert into public.inventory_members (user_id)
   select id from auth.users where lower(email) = lower('usuario@empresa.com')
   on conflict (user_id) do nothing;
   ```

5. En cada PC, iniciar la aplicación, guardar la URL y la clave pública, solicitar un código para el correo autorizado y verificarlo. La contraseña no se usa ni se guarda.

Row Level Security limita la lectura a los miembros autorizados; las cargas pasan por una función protegida que valida el formato y reemplaza el catálogo atómicamente. No cargues un XML hasta confirmar el proyecto, la migración y el acceso de la cuenta.

## Ejecutar y compilar en Windows

Se requiere Python 3.10 o superior para ejecutar desde el código:

```powershell
python -m pip install -r requirements.txt
python app.py
```

Para empaquetar y crear el instalador, instala Inno Setup 6 y ejecuta:

```powershell
.\scripts\build_windows.ps1
```

Si PowerShell bloquea scripts, usa `scripts\build_windows.cmd` desde CMD. La aplicación y el instalador se generan bajo `dist\`.

## Pruebas y guía

```powershell
python -m unittest discover -s tests -v
python scripts\generate_user_guide.py
```

La guía en español está en [`GUIA_DE_USO.pdf`](GUIA_DE_USO.pdf). Las pruebas usan únicamente datos sintéticos.

## Protección de datos

- No guardes `INVENTARIO.xml`, `catalogo_db.js`, contraseñas, tokens ni claves `service_role` en este repositorio.
- `.gitignore` excluye XML de inventario, catálogos locales, configuraciones y resultados de compilación.
- La interfaz web local heredada se mantiene aparte; este repositorio contiene el cliente Windows y su backend Supabase.
