#!/usr/bin/env bash
# Prueba instalar.sh en una máquina virtual limpia (Debian 13 genericcloud, qemu + KVM, sin GPU).
#
# Copia a la VM por ssh, como si vinieran en un disco USB, una copia del repositorio sin .env, datos ni resultados
# y solo los modelos que usa la prueba (los de Ollama y de Hugging Face del equipo, para no descargarlos de nuevo).
# El kernel «cloud» de Debian no trae 9p, así que no se usan carpetas compartidas. La VM sí tiene internet (apt,
# Docker, uv).
#
# Uso:  scripts/probar_instalador_vm.sh preparar     # disco, semilla cloud-init y copia del repo
#       scripts/probar_instalador_vm.sh arrancar     # arranca la VM en segundo plano (ssh en localhost:2222)
#       scripts/probar_instalador_vm.sh copiar       # repo y modelos a ~/usb dentro de la VM (~11 GB)
#       scripts/probar_instalador_vm.sh instalar     # corre el instalador dentro (fruticola, demo, qwen3.5:9b)
#       scripts/probar_instalador_vm.sh ssh [cmd]    # entra a la VM
#       scripts/probar_instalador_vm.sh apagar
#
# Variables: VM_DIR (~/vm/ia-local-pymes-prueba), VM_RAM (12G), VM_CPUS (8), MODELOS (de OLLAMA_MODELS o
# /usr/share/ollama/.ollama/models), HF (HF_HOME del .env).

set -euo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
VM_DIR=${VM_DIR:-$HOME/vm/ia-local-pymes-prueba}
VM_RAM=${VM_RAM:-12G}; VM_CPUS=${VM_CPUS:-8}
IMG=$VM_DIR/debian-13-genericcloud-amd64.qcow2
DISK=$VM_DIR/disco.qcow2
KEY=$VM_DIR/llave
MODELOS=${MODELOS:-$(systemctl show ollama -p Environment --value | tr ' ' '\n' | sed -n 's/^OLLAMA_MODELS=//p')}
MODELOS=${MODELOS:-/usr/share/ollama/.ollama/models}
HF=${HF:-$(sed -n 's/^HF_HOME=//p' "$REPO/.env")}
SSH=(ssh -i "$KEY" -p 2222 -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR prueba@localhost)

case ${1:-} in
preparar)
  [[ -f $IMG ]] || { echo "Falta $IMG (descargar de cloud.debian.org y verificar SHA512SUMS)"; exit 1; }
  qemu-img create -q -f qcow2 -b "$IMG" -F qcow2 "$DISK" 80G
  [[ -f $KEY ]] || ssh-keygen -q -t ed25519 -N "" -f "$KEY"
  mkdir -p "$VM_DIR/repo"
  rm -rf "$VM_DIR/repo/ia-local-pymes"
  # copia del repositorio tal como lo recibiría un cliente: sin secretos, datos, entornos ni resultados
  tar -C "$REPO/.." --exclude-vcs --exclude='.venv' --exclude='.env' --exclude='data' --exclude='eval/resultados' \
      --exclude='__pycache__' --exclude='semantica/wren' -cf - "$(basename "$REPO")" | tar -C "$VM_DIR/repo" -xf -
  [[ $(basename "$REPO") == ia-local-pymes ]] || mv "$VM_DIR/repo/$(basename "$REPO")" "$VM_DIR/repo/ia-local-pymes"
  cat > "$VM_DIR/user-data" <<EOF
#cloud-config
hostname: pyme-prueba
users:
  - name: prueba
    sudo: ALL=(ALL) NOPASSWD:ALL
    shell: /bin/bash
    ssh_authorized_keys: ["$(cat "$KEY.pub")"]
EOF
  printf 'instance-id: pyme-prueba-%s\nlocal-hostname: pyme-prueba\n' "$(date +%s)" > "$VM_DIR/meta-data"
  genisoimage -quiet -output "$VM_DIR/semilla.iso" -volid cidata -joliet -rock "$VM_DIR/user-data" "$VM_DIR/meta-data"
  echo "VM preparada en $VM_DIR (disco de 80 GB sobre la imagen original, que no se modifica)" ;;
arrancar)
  qemu-system-x86_64 -enable-kvm -cpu host -smp "$VM_CPUS" -m "$VM_RAM" -name pyme-prueba \
    -drive file="$DISK",if=virtio -drive file="$VM_DIR/semilla.iso",if=virtio,media=cdrom \
    -netdev user,id=n0,hostfwd=tcp:127.0.0.1:2222-:22,hostfwd=tcp:127.0.0.1:3100-:3000 -device virtio-net,netdev=n0 \
    -display none -daemonize -pidfile "$VM_DIR/qemu.pid" -serial file:"$VM_DIR/consola.log"
  for _ in $(seq 60); do "${SSH[@]}" true 2>/dev/null && break; sleep 3; done
  "${SSH[@]}" 'cloud-init status --wait >/dev/null; uname -r; nproc; free -g | head -2; df -h / | tail -1' ;;
copiar)
  tar -C "$VM_DIR/repo" -cf - ia-local-pymes | "${SSH[@]}" 'tar -C ~ -xf -'
  # modelos de Ollama: manifiesto y blobs de cada uno, con la misma estructura de carpetas
  files=$(for m in qwen3.5:9b bge-m3:latest; do
    man=manifests/registry.ollama.ai/library/${m%%:*}/${m#*:}; echo "$man"
    python3 -c 'import json,sys; m=json.load(open(sys.argv[1])); [print("blobs/"+d["digest"].replace(":","-")) for d in [m["config"]]+m["layers"]]' "$MODELOS/$man"
  done)
  "${SSH[@]}" 'mkdir -p ~/usb/ollama ~/usb/hf'
  # shellcheck disable=SC2086
  tar -C "$MODELOS" -cf - $files | "${SSH[@]}" 'tar -C ~/usb/ollama -xf -'
  tar -C "$HF" -cf - hub/models--BAAI--bge-reranker-v2-m3 hub/models--urchade--gliner_multi_pii-v1 \
      hub/models--microsoft--mdeberta-v3-base | "${SSH[@]}" 'tar -C ~/usb/hf -xf -'
  "${SSH[@]}" 'du -sh ~/usb/* ~/ia-local-pymes' ;;
instalar)
  "${SSH[@]}" 'cd ~/ia-local-pymes && ./instalar.sh --dominio fruticola --demo --modelos ~/usb/ollama --hf ~/usb/hf --modelo qwen3.5:9b --si' ;;
ssh)
  shift; "${SSH[@]}" "$@" ;;
apagar)
  "${SSH[@]}" 'sudo poweroff' 2>/dev/null || true
  sleep 5; [[ -f $VM_DIR/qemu.pid ]] && kill "$(cat "$VM_DIR/qemu.pid")" 2>/dev/null || true ;;
*) sed -n '2,15p' "$0"; exit 2 ;;
esac
