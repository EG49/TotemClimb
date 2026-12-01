#!/usr/bin/env bash
#
# Deja el sistema funcionando en un servidor Ubuntu recién creado.
#
# Pensado para correrse UNA vez, sobre Ubuntu 24.04 LTS limpio. Hace
# todo: paquetes, base de datos, la aplicación detrás de nginx, el
# certificado HTTPS, el cortafuegos y el respaldo diario.
#
# Uso, como root:
#
#     bash instalar_servidor.sh sistema.midominio.com correo@midominio.com
#
# El dominio tiene que estar YA apuntando a la IP de este servidor
# antes de correrlo: el certificado de Let's Encrypt se emite
# comprobando que el dominio responde acá, y si todavía no apunta,
# falla. En Cloudflare es un registro A con la nube EN GRIS (DNS only).
#
# Si lo corre dos veces no rompe nada: salta lo que ya está hecho.
#
# Lo que NO hace, a propósito:
#   - Crear el primer empleado. Eso es `python -m scripts.crear_admin`,
#     interactivo, y al final le dice cómo.
#   - Cargar datos. La base queda vacía, con el catálogo del esquema.

set -euo pipefail

DOMINIO="${1:-}"
CORREO="${2:-}"

if [[ -z "$DOMINIO" || -z "$CORREO" ]]; then
    cat <<'AYUDA'
Faltan datos.

    bash instalar_servidor.sh <dominio> <correo>

  dominio  El nombre por el que se va a entrar al sistema, ya
           apuntando a este servidor. Por ejemplo:
           sistema.totemclimb.com

  correo   Para los avisos de Let's Encrypt cuando el certificado
           esté por vencer. Uno que alguien lea.
AYUDA
    exit 1
fi

if [[ "$(id -u)" -ne 0 ]]; then
    echo "Esto tiene que correr como root. Pruebe con: sudo bash $0 $*"
    exit 1
fi

USUARIO="totem"
RAIZ="/opt/totem"            # el repositorio clonado
APP="$RAIZ/totem"            # la aplicación, dentro del repositorio
VENV="$RAIZ/venv"
REPO="https://github.com/EG49/TotemClimb.git"
BASE="totem"

paso() { echo; echo "=== $* ==="; }

# ---------------------------------------------------------------
paso "Comprobando que el dominio apunte acá"
# ---------------------------------------------------------------
# Se mira antes de instalar nada. Si el DNS todavía no propagó, es
# mejor enterarse ahora que veinte minutos después, cuando falle el
# certificado y haya que adivinar por qué.
MI_IP="$(curl -fsS --max-time 10 https://api.ipify.org || echo "")"
IP_DOMINIO="$(getent hosts "$DOMINIO" | awk '{print $1}' | head -1 || echo "")"

if [[ -z "$IP_DOMINIO" ]]; then
    echo "AVISO: $DOMINIO todavía no resuelve a ninguna dirección."
    echo "       El DNS puede tardar unos minutos. Si acaba de crear"
    echo "       el registro, espere y vuelva a correr esto."
elif [[ -n "$MI_IP" && "$IP_DOMINIO" != "$MI_IP" ]]; then
    echo "AVISO: $DOMINIO apunta a $IP_DOMINIO y este servidor es $MI_IP."
    echo "       Si está usando Cloudflare con la nube naranja, esa es"
    echo "       la IP de Cloudflare: póngala en gris (DNS only) hasta"
    echo "       que el certificado esté emitido."
else
    echo "$DOMINIO -> $IP_DOMINIO, correcto."
fi

# ---------------------------------------------------------------
paso "Instalando paquetes"
# ---------------------------------------------------------------
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get upgrade -y -qq
apt-get install -y -qq \
    python3 python3-venv python3-dev \
    postgresql postgresql-contrib libpq-dev \
    nginx certbot python3-certbot-nginx \
    git ufw unattended-upgrades build-essential curl

# Los parches de seguridad se instalan solos. En un servidor que nadie
# mira a diario, esto es la diferencia entre estar al día y enterarse
# por las malas.
dpkg-reconfigure -f noninteractive unattended-upgrades

# ---------------------------------------------------------------
paso "Hora del servidor"
# ---------------------------------------------------------------
# Los servidores vienen en UTC. El sistema pregunta la fecha con
# date.today() en veintiseis sitios, sin saber nada de zonas
# horarias, asi que la hora de la maquina ES la hora del gimnasio.
#
# Con el servidor en UTC, desde las 19:00 de Ecuador la fecha ya es
# la del dia siguiente: una venta de las ocho de la noche del jueves
# queda facturada el viernes, las membresias arrancan corridas un
# dia, "Ingreso de hoy" se reinicia a las siete de la tarde y la
# promo del jueves empieza a avisar el jueves por la noche.
#
# En la maquina de Windows no se veia porque ya estaba en hora local.
ZONA="${TOTEM_ZONA:-America/Guayaquil}"
if [[ "$(timedatectl show -p Timezone --value)" != "$ZONA" ]]; then
    timedatectl set-timezone "$ZONA"
    echo "Zona horaria puesta en $ZONA."
else
    echo "Ya estaba en $ZONA."
fi
echo "Ahora son las $(date '+%H:%M del %d/%m/%Y')."

# ---------------------------------------------------------------
paso "Creando el usuario del sistema"
# ---------------------------------------------------------------
# La aplicación no corre como root. Si algún día alguien encuentra la
# forma de ejecutar algo a través de ella, que sea con los permisos de
# este usuario y no con los de la máquina entera.
if ! id "$USUARIO" &>/dev/null; then
    adduser --system --group --home "$RAIZ" --shell /usr/sbin/nologin "$USUARIO"
    echo "Usuario $USUARIO creado."
else
    echo "El usuario $USUARIO ya existía."
fi

# ---------------------------------------------------------------
paso "Trayendo el código"
# ---------------------------------------------------------------
# El repositorio pertenece al usuario "totem" y este script corre como
# root. Git se niega a trabajar sobre un repositorio de otro dueño --
# es una proteccion razonable, porque un repositorio ajeno puede traer
# comandos en su configuracion -- asi que hay que declarar que este en
# particular es de fiar. Sin esto, la segunda corrida falla siempre.
if ! git config --global --get-all safe.directory 2>/dev/null \
     | grep -qx "$RAIZ"; then
    git config --global --add safe.directory "$RAIZ"
fi

if [[ -d "$RAIZ/.git" ]]; then
    # Este script vive DENTRO del repositorio que acaba de actualizar,
    # asi que el reset puede estar reescribiendo el archivo que bash
    # esta leyendo en este momento. Bash lo lee por posicion y no
    # entero de una vez, de modo que si el contenido cambia a mitad de
    # camino puede seguir ejecutando desde el byte equivocado del
    # archivo nuevo -- y lo que pase despues es cualquier cosa.
    #
    # Por eso se mira si el script cambio y, si cambio, se vuelve a
    # empezar con la version nueva. La variable evita que eso se
    # repita para siempre.
    antes="$(sha256sum "$0" 2>/dev/null | cut -d' ' -f1)"

    git -C "$RAIZ" fetch --quiet origin
    git -C "$RAIZ" reset --hard --quiet origin/main
    echo "Código actualizado a lo último de main."

    despues="$(sha256sum "$0" 2>/dev/null | cut -d' ' -f1)"
    if [[ -n "$antes" && "$antes" != "$despues" && -z "${TOTEM_REINICIADO:-}" ]]; then
        echo "El instalador se actualizó a sí mismo. Empezando de nuevo"
        echo "con la versión nueva."
        echo
        export TOTEM_REINICIADO=1
        exec bash "$0" "$@"
    fi
else
    rm -rf "$RAIZ"
    git clone --quiet "$REPO" "$RAIZ"
    echo "Código clonado."
fi
chown -R "$USUARIO:$USUARIO" "$RAIZ"

# ---------------------------------------------------------------
paso "Preparando Python"
# ---------------------------------------------------------------
if [[ ! -d "$VENV" ]]; then
    python3 -m venv "$VENV"
fi
"$VENV/bin/pip" install --quiet --upgrade pip
"$VENV/bin/pip" install --quiet -r "$APP/requirements.txt"
"$VENV/bin/pip" install --quiet gunicorn
chown -R "$USUARIO:$USUARIO" "$VENV"
echo "Dependencias instaladas."

# ---------------------------------------------------------------
paso "Base de datos"
# ---------------------------------------------------------------
# La clave se genera acá y no la elige nadie: una clave que alguien
# escribe es una clave que alguien recuerda, y las que se recuerdan se
# reutilizan. Queda solo en el .env, que es legible nada más por el
# usuario de la aplicación.
# Quien manda es el .env: si existe, trae la clave con la que la
# aplicacion se conecta y el rol no se toca. Si no existe, la clave
# que tenga el rol no le sirve a nadie -- nadie la sabe -- asi que se
# le pone una nueva y se escribe en el .env mas abajo.
#
# Esto pasa de verdad: si una corrida crea el rol y se corta antes de
# escribir el .env, la clave queda perdida. Antes el script se
# plantaba y pedia borrar el rol a mano, cosa que encima falla cuando
# el rol ya es dueño de la base.
EXISTE_ROL="$(sudo -u postgres psql -tAc \
    "SELECT 1 FROM pg_roles WHERE rolname='$USUARIO'")"

if [[ -f "$APP/.env" ]] && grep -q '^DATABASE_URL=' "$APP/.env"; then
    CLAVE_BASE=""
    echo "Ya hay un .env: se conserva la clave que tiene."
    if [[ -z "$EXISTE_ROL" ]]; then
        echo "AVISO: hay .env pero el rol $USUARIO no existe en"
        echo "       PostgreSQL. Si la aplicación no conecta, borre"
        echo "       el .env y vuelva a correr esto."
    fi
else
    CLAVE_BASE="$(openssl rand -base64 30 | tr -d '/+=' | head -c 32)"
    if [[ -n "$EXISTE_ROL" ]]; then
        sudo -u postgres psql -q -c \
            "ALTER ROLE $USUARIO WITH LOGIN PASSWORD '$CLAVE_BASE'"
        echo "El rol ya existía y su clave no la sabía nadie: se le"
        echo "puso una nueva."
    else
        sudo -u postgres psql -q -c \
            "CREATE ROLE $USUARIO LOGIN CREATEDB PASSWORD '$CLAVE_BASE'"
        echo "Rol de base de datos creado."
    fi
fi

if ! sudo -u postgres psql -tAc "SELECT 1 FROM pg_database WHERE datname='$BASE'" | grep -q 1; then
    sudo -u postgres psql -q -c "CREATE DATABASE $BASE OWNER $USUARIO"
    echo "Base $BASE creada."
    sudo -u postgres psql -q -v ON_ERROR_STOP=1 -d "$BASE" \
        -f "$APP/Sql/totem-schema-v4.sql"
    echo "  totem-schema-v4.sql"
else
    echo "La base $BASE ya existía."
fi

# Las migraciones se corren SIEMPRE, no solo al crear la base. Todas
# son idempotentes: la segunda vez no hacen nada. Asi, si una corrida
# se corta a la mitad, volver a correr esto la termina -- antes se
# saltaba el bloque entero y dejaba la base sin columnas, que es
# justo el estado en el que uno no quiere quedarse sin darse cuenta.
#
# El esquema y después los alters, en este orden. El esquema v4 no
    # trae lo del SRI, la identificación en facturas, Contífico ni el
    # día de los planes: todo eso vino después y vive en los alters.
# Esta secuencia está comprobada contra una base que funciona:
# produce exactamente las mismas 190 columnas.
MIGRACIONES=(
        alter-cobrar.sql
        alter-empleados.sql
        alter-productos-activo.sql
        alter-captacion.sql
        alter-gastos.sql
        alter-precios-iva.sql
        alter-correos-evento.sql
        alter-sri-secuenciales.sql
        alter-sri-bloques.sql
        alter-bitacora-sri.sql
        alter-envios-correo.sql
        alter-identificacion-factura.sql
        alter-contifico.sql
        alter-plan-dia-semana.sql
)
for archivo in "${MIGRACIONES[@]}"; do
    sudo -u postgres psql -q -v ON_ERROR_STOP=1 -d "$BASE" \
        -f "$APP/Sql/$archivo"
    printf '  %s\n' "$archivo"
done

# CREATEDB hace falta para VERIFICAR el respaldo: la comprobacion
# restaura el volcado en una base aparte y compara los conteos. Sin
# permiso para crearla, el respaldo se genera pero nadie puede decir
# si sirve -- que es justo lo que no queremos de un respaldo.
sudo -u postgres psql -q -c "ALTER ROLE $USUARIO CREATEDB"

sudo -u postgres psql -q -d "$BASE" -c \
    "GRANT ALL ON ALL TABLES IN SCHEMA public TO $USUARIO;
     GRANT ALL ON ALL SEQUENCES IN SCHEMA public TO $USUARIO;
     ALTER SCHEMA public OWNER TO $USUARIO"

# La zona horaria de PostgreSQL es OTRA cosa que la del sistema.
#
# Doce columnas traen DEFAULT CURRENT_TIMESTAMP, asi que la hora de
# cada factura, abono y registro de bitacora la pone la base, no
# Python. El paquete de Debian deja a PostgreSQL en Etc/UTC y no le
# hace caso a timedatectl, asi que el servidor puede estar en hora de
# Ecuador y la base seguir cinco horas adelantada. Las ventas de la
# noche caen en el dia siguiente y eso no se nota mirando la pantalla.
#
# Esto es lo mismo que la aplicacion fija por conexion en app/db.py.
# Va en los dos lados a proposito: aqui queda bien lo que se consulte
# con psql a mano, y alla queda bien aunque el servidor se reinstale.
sudo -u postgres psql -q -c "ALTER SYSTEM SET timezone = '$ZONA'"
sudo -u postgres psql -q -c "ALTER SYSTEM SET log_timezone = '$ZONA'"
sudo -u postgres psql -q -c "SELECT pg_reload_conf()" >/dev/null
echo "PostgreSQL en hora de $ZONA: $(sudo -u postgres psql -tAc \
    "SELECT current_setting('TIMEZONE')")"

# ---------------------------------------------------------------
paso "Configuración de la aplicación"
# ---------------------------------------------------------------
if [[ -n "$CLAVE_BASE" ]]; then
    SECRETO="$(openssl rand -base64 48 | tr -d '\n')"
    cat > "$APP/.env" <<ENV
# Generado por instalar_servidor.sh. No subir nunca a git.
DATABASE_URL=postgresql://$USUARIO:$CLAVE_BASE@localhost:5432/$BASE
SECRET_KEY=$SECRETO

# Las facturas las emite Contifico a partir del Excel diario. Este
# sistema no manda nada al SRI.
FACTURACION_ELECTRONICA=externa

# La cookie de sesión viaja solo por HTTPS. Arranca apagada a
# propósito: con el certificado todavía sin emitir, el navegador no
# devolvería la cookie y nadie podría entrar, sin ningún mensaje que
# explicara por qué. Este script la enciende al final, cuando el
# certificado ya está.
#
# Ojo: se compara con el texto exacto "True", con mayúscula.
SESSION_COOKIE_SECURE=False

# Correo saliente. Vacío hasta que se configure: el sistema arranca
# igual y simplemente no ofrece el envío.
MAIL_SERVIDOR=
MAIL_PUERTO=587
MAIL_TLS=True
MAIL_USUARIO=
MAIL_PASSWORD=
MAIL_REMITENTE=
MAIL_NOMBRE_REMITENTE=Totem Climb Gym
ENV
    echo ".env generado con claves nuevas."
else
    echo "El .env que ya estaba se deja intacto."
fi
chown "$USUARIO:$USUARIO" "$APP/.env"
chmod 600 "$APP/.env"

# ---------------------------------------------------------------
paso "Servicio"
# ---------------------------------------------------------------
# Gunicorn escucha en un socket del sistema de archivos, no en un
# puerto: así nadie puede llegar a la aplicación saltándose nginx.
#
# Dos procesos alcanzan de sobra. Con uno solo, mientras alguien
# genera un Excel el resto espera.
mkdir -p /run/totem
chown "$USUARIO:$USUARIO" /run/totem

cat > /etc/systemd/system/totem.service <<UNIDAD
[Unit]
Description=Totem Climb Gym
After=network.target postgresql.service
Requires=postgresql.service

[Service]
Type=notify
User=$USUARIO
Group=$USUARIO
WorkingDirectory=$APP
Environment="PATH=$VENV/bin"
ExecStart=$VENV/bin/gunicorn \\
    --workers 2 \\
    --bind unix:/run/totem/totem.sock \\
    --timeout 120 \\
    --access-logfile - \\
    --error-logfile - \\
    "run:app"
RuntimeDirectory=totem
Restart=always
RestartSec=5

# Que la aplicación no pueda tocar lo que no es suyo, por si algún día
# alguien consigue ejecutar algo a través de ella.
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=$APP

[Install]
WantedBy=multi-user.target
UNIDAD

systemctl daemon-reload
systemctl enable --quiet totem
systemctl restart totem
sleep 3
if systemctl is-active --quiet totem; then
    echo "El servicio está corriendo."
else
    echo "El servicio no arrancó. Mire qué pasó con:"
    echo "    journalctl -u totem -n 40 --no-pager"
    exit 1
fi

# ---------------------------------------------------------------
paso "nginx"
# ---------------------------------------------------------------
cat > /etc/nginx/sites-available/totem <<NGINX
server {
    listen 80;
    server_name $DOMINIO;

    # Los contratos de deslinde escaneados pueden pesar.
    client_max_body_size 25M;

    location /static/ {
        alias $APP/app/static/;
        expires 30d;
        access_log off;
    }

    location / {
        proxy_pass http://unix:/run/totem/totem.sock;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_read_timeout 120s;
    }
}
NGINX

ln -sf /etc/nginx/sites-available/totem /etc/nginx/sites-enabled/totem
rm -f /etc/nginx/sites-enabled/default
nginx -t
systemctl reload nginx
echo "nginx configurado para $DOMINIO."

# ---------------------------------------------------------------
paso "Cortafuegos"
# ---------------------------------------------------------------
# Solo SSH y web. En particular, el 5432 de PostgreSQL queda cerrado:
# la base solo se usa desde esta misma máquina y no tiene por qué
# verse desde internet.
ufw --force reset >/dev/null
ufw default deny incoming >/dev/null
ufw default allow outgoing >/dev/null
ufw allow OpenSSH >/dev/null
ufw allow 'Nginx Full' >/dev/null
ufw --force enable >/dev/null
echo "Abiertos: SSH, 80 y 443. Todo lo demás, cerrado."

# ---------------------------------------------------------------
paso "HTTPS"
# ---------------------------------------------------------------
# Sin esto, la contraseña con la que alguien entra al sistema viaja en
# texto plano por internet.
if certbot --nginx -d "$DOMINIO" --non-interactive --agree-tos \
           -m "$CORREO" --redirect; then
    echo "Certificado emitido. El sistema responde por HTTPS."
    echo "La renovación automática ya viene configurada por certbot."

    # Ahora que hay HTTPS, la cookie de sesión deja de viajar en
    # claro. Antes del certificado esto habría dejado a todo el
    # mundo sin poder entrar.
    sed -i 's/^SESSION_COOKIE_SECURE=.*/SESSION_COOKIE_SECURE=True/' \
        "$APP/.env"
    systemctl restart totem
    echo "La cookie de sesión ya solo viaja por HTTPS."
else
    echo
    echo "No se pudo emitir el certificado. El sistema FUNCIONA, pero"
    echo "por HTTP, y eso no sirve para usarlo de verdad."
    echo
    echo "Lo más común es que el dominio todavía no apunte acá, o que"
    echo "esté detrás de la nube naranja de Cloudflare. Arréglelo y"
    echo "corra solo esto:"
    echo
    echo "    certbot --nginx -d $DOMINIO -m $CORREO --agree-tos --redirect"
    echo
    echo "Y cuando funcione, ponga en $APP/.env:"
    echo "    SESSION_COOKIE_SECURE=True"
    echo "y reinicie con: systemctl restart totem"
fi

# ---------------------------------------------------------------
paso "Respaldo diario"
# ---------------------------------------------------------------
# A las 03:14 y no a las 03:00: a las horas en punto arrancan las
# tareas de medio mundo.
mkdir -p /var/respaldos-totem
chown "$USUARIO:$USUARIO" /var/respaldos-totem

cat > /etc/systemd/system/totem-respaldo.service <<UNIDAD
[Unit]
Description=Respaldo de la base de Totem
After=postgresql.service

[Service]
Type=oneshot
User=$USUARIO
WorkingDirectory=$APP
Environment="RESPALDOS_DIR=/var/respaldos-totem"
ExecStart=$VENV/bin/python -m scripts.respaldo
UNIDAD

cat > /etc/systemd/system/totem-respaldo.timer <<TEMPORIZADOR
[Unit]
Description=Respaldo diario de Totem

[Timer]
OnCalendar=*-*-* 03:14:00
Persistent=true

[Install]
WantedBy=timers.target
TEMPORIZADOR

systemctl daemon-reload
if [[ -f "$APP/scripts/respaldo.py" ]]; then
    systemctl enable --now --quiet totem-respaldo.timer
    echo "Respaldo diario programado a las 03:14."
else
    echo "Todavía no está scripts/respaldo.py en main, así que el"
    echo "respaldo queda preparado pero apagado. Cuando se mergee,"
    echo "enciéndalo con:"
    echo "    systemctl enable --now totem-respaldo.timer"
fi

# ---------------------------------------------------------------
paso "Listo"
# ---------------------------------------------------------------
cat <<FIN

El sistema está en:  https://$DOMINIO

Falta una sola cosa, y es interactiva porque hay que elegir una
contraseña: crear el primer empleado.

    cd $APP
    sudo -u $USUARIO $VENV/bin/python -m scripts.crear_admin

Después entre, y antes de usarlo en serio cargue los datos del
gimnasio en Configuración: nombre, RUC y dirección salen impresos en
cada comprobante.

Para comprobar que la base quedó completa:

    sudo -u postgres psql -d $BASE -f $APP/Sql/verificar.sql

Cosas que conviene saber de esta máquina:

  Ver los registros          journalctl -u totem -f
  Reiniciar el sistema       systemctl restart totem
  Actualizar a lo último     bash $APP/scripts/instalar_servidor.sh $DOMINIO $CORREO
  Respaldos                  /var/respaldos-totem
  Probar un respaldo ahora   systemctl start totem-respaldo.service

Los respaldos se quedan en ESTA máquina. Si el servidor se pierde,
se pierden con él: cópielos a otro lado de vez en cuando.

FIN
