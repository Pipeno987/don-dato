@echo off
rem Prepara y mantiene los datos de TU empresa en Windows, con Docker Desktop y Ollama. Guia: docs/DATOS_PROPIOS.md
rem Hace lo mismo que escritorio/empresa.sh, que es para Mac (si cambias uno, cambia el otro).
setlocal
cd /d "%~dp0"
for /f "tokens=2 delims=:" %%p in ('chcp') do set "PAGINA=%%p"
chcp 65001 >nul
call :principal %*
set "RESULTADO=%errorlevel%"
if defined PAGINA chcp %PAGINA% >nul
exit /b %RESULTADO%

:principal
set "ACCION="
for %%a in (crear leer revisar instalar cargar usuarios probar) do if /i "%~1"=="%%a" set "ACCION=%%a"
if not defined ACCION goto :ayuda
if "%~2"=="" goto :ayuda

docker info >nul 2>&1
if errorlevel 1 (
  echo Docker no responde. Abre Docker Desktop, espera a que parta y repite el comando.
  exit /b 1
)
set "EMPRESA_CARPETA=%CD%"
set "EMPRESA_COMANDO=.\empresa"
set "EMPRESA_RAM_GB="
for /f %%m in ('powershell -NoProfile -Command "[math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory/1GB)" 2^>nul') do set "EMPRESA_RAM_GB=%%m"
set "SOLA=docker compose --progress quiet -f escritorio/herramienta.yml run --rm herramienta"
set "TODO=docker compose --progress quiet -f escritorio/empresa.yml"
set "CONECTADA=%TODO% run --rm herramienta"

docker image inspect don-dato/asistente:empresa >nul 2>&1
if errorlevel 1 (
  echo La primera vez se prepara el programa: descarga cerca de 1 GB y tarda varios minutos.
  docker compose -f escritorio/herramienta.yml build herramienta || exit /b 1
)
goto :%ACCION%

:crear
:leer
:revisar
%SOLA% %*
exit /b %errorlevel%

:instalar
%SOLA% preparar "%~2" || exit /b 1
docker compose -f escritorio/empresa.yml build asistente || exit /b 1
goto :aplicar

:cargar
%SOLA% instalada "%~2" || exit /b 1
goto :aplicar

:usuarios
:probar
%SOLA% instalada "%~2" || exit /b 1
%CONECTADA% %*
exit /b %errorlevel%

:aplicar
%CONECTADA% datos "%~2" || exit /b 1
rem permisos finales de la base, ya con todos los roles
%TODO% exec -T db bash /docker-entrypoint-initdb.d/02-endurecer.sh >nul || exit /b 1
echo.
echo Levantando el chat. La primera vez descarga cerca de 500 MB; luego tarda 1 o 2 minutos.
%TODO% up -d --wait --force-recreate asistente || exit /b 1
%TODO% up -d --wait || exit /b 1
%CONECTADA% cuentas "%~2" || exit /b 1
%CONECTADA% listo "%~2"
exit /b %errorlevel%

:ayuda
echo Prepara y mantiene los datos de tu empresa. La guia paso a paso: docs\DATOS_PROPIOS.md
echo.
echo   .\empresa crear "Mi Empresa"      crea la carpeta donde van las planillas
echo   .\empresa leer mi_empresa         mira las planillas y escribe la ficha, un Excel que tu corriges
echo   .\empresa revisar mi_empresa      revisa la ficha y cada fila de las planillas; no toca la base
echo   .\empresa instalar mi_empresa     instala todo: claves, base de datos, chat y cuentas
echo   .\empresa cargar mi_empresa       aplica planillas nuevas o cambios en la ficha
echo   .\empresa usuarios mi_empresa     crea las cuentas de la hoja Usuarios
echo   .\empresa probar mi_empresa       hace las preguntas de la ficha y compara las respuestas
exit /b 2
