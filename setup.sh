# https://stackoverflow.com/questions/59895/how-can-i-get-the-source-directory-of-a-bash-script-from-within-the-script-itsel
# Portable way to get current directory
SPACK_STACK_DIR=$( cd -- "$( dirname -- "${BASH_SOURCE[0]}" )" &> /dev/null && pwd )

hostname=$(hostname -f)
case $hostname in
  *acorn.wcoss2*)
    . ${SPACK_STACK_DIR}/configs/sites/tier1/wcoss2/setup.sh
    ;;
  *atlantis*)
    . ${SPACK_STACK_DIR}/configs/sites/tier1/atlantis/setup.sh
    ;;
  *barfoot*)
    . ${SPACK_STACK_DIR}/configs/sites/tier2/barfoot/setup.sh
    ;;
  *blueback*)
    . ${SPACK_STACK_DIR}/configs/sites/tier1/blueback/setup.sh
    ;;
  *derecho*)
    . ${SPACK_STACK_DIR}/configs/sites/tier1/derecho/setup.sh
    ;;
  *fran*)
    . ${SPACK_STACK_DIR}/configs/sites/tier2/fran/setup.sh
    ;;
  *Hercules*)
    . ${SPACK_STACK_DIR}/configs/sites/tier1/hercules/setup.sh
    ;;
  *jean*)
    . ${SPACK_STACK_DIR}/configs/sites/tier2/jean/setup.sh
    ;;
  *narwhal*)
    . ${SPACK_STACK_DIR}/configs/sites/tier1/narwhal/setup.sh
    ;;
  *nautilus*)
    . ${SPACK_STACK_DIR}/configs/sites/tier1/nautilus/setup.sh
    ;;
  *Orion*)
    . ${SPACK_STACK_DIR}/configs/sites/tier1/orion/setup.sh
    ;;
  *raider*)
    . ${SPACK_STACK_DIR}/configs/sites/tier2/raider/setup.sh
    ;;
  *wheat*)
    . ${SPACK_STACK_DIR}/configs/sites/tier2/wheat/setup.sh
    ;;
esac

export SPACK_STACK_DIR
echo "Setting environment variable SPACK_STACK_DIR to ${SPACK_STACK_DIR}"

# Avoid using ~/.spack or XDG user directories (~/.config/spack, ~/.local/{share,state}/spack, ~/.cache/spack)
export SPACK_DISABLE_LOCAL_CONFIG=true
export SPACK_DATA_HOME=${SPACK_STACK_DIR}/cache/data_home
export SPACK_STATE_HOME=${SPACK_STACK_DIR}/cache/state_home
export SPACK_CACHE_HOME=${SPACK_STACK_DIR}/cache/user_cache
export SPACK_USER_CACHE_PATH=${SPACK_STACK_DIR}/cache/user_cache

echo "Enabling shell completions for spack-stack extensions..."
${SPACK_STACK_DIR}/spack/bin/spack commands --update-completion
source ${SPACK_STACK_DIR}/spack/share/spack/setup-env.sh
echo "Sourcing spack environment ${SPACK_STACK_DIR}/spack/share/spack/setup-env.sh"

# Avoid using ~/.spack directory for bootstraping
echo "Changing bootstrap path to $(spack bootstrap root '$spack/bootstrap')"

echo "Enabling the spack-stack extension"
spack config --scope defaults add 'config:extensions:${SPACK_STACK_DIR}/spack-ext/lib/spack-stack'

echo "Configuring Spack repositories for spack-stack"
SPACK_REPOS_CONFIG="${SPACK_ROOT}/etc/spack/repos.yaml"
mkdir -p "$(dirname "${SPACK_REPOS_CONFIG}")"
cat > "${SPACK_REPOS_CONFIG}" <<EOF
repos:
  builtin: ${SPACK_STACK_DIR}/repos/builtin/repos/spack_repo/builtin
  spack_stack: ${SPACK_STACK_DIR}/repos/spack_stack/spack_repo/spack_stack
EOF

# Get the current hash of the spack-stack code
export SPACK_STACK_HASH=`cd $SPACK_STACK_DIR && git rev-parse --short HEAD`
echo "Current hash of spack-stack is ${SPACK_STACK_HASH}"
