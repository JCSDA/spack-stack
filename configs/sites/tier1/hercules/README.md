# Installing spack-stack 2.2.0 on Hercules (MSU)

These steps install the spack-stack 2.2.0 `unified-dev` environments on MSU Hercules (Rocky Linux 9), using the
`hercules` site configuration:

| Environment | Compiler | MPI |
|---|---|---|
| `ue-oneapi-2025.3.1` | intel-oneapi-compilers 2025.3.1 | intel-oneapi-mpi 2021.17 |
| `ue-gcc-14.2.0` | gcc 14.2.0 | openmpi 4.1.6 |

Installed environments (full paths):

- `/apps/contrib/spack-stack/spack-stack-2.2.0/envs/ue-oneapi-2025.3.1`
- `/apps/contrib/spack-stack/spack-stack-2.2.0/envs/ue-gcc-14.2.0`

Each compiler takes two passes:

1. Build all packages from source in a `ue-<compiler>-build` environment, then push them to the
   local binary cache (`/apps/contrib/spack-stack/build-cache`).
2. Create the final `ue-<compiler>` environment and install it from that binary cache only.

Both environments use `padded_length: 200`, so binaries in the cache can be relocated to the final
install path.

Paths used below:

| Item | Path |
|---|---|
| spack-stack clone | `/apps/contrib/spack-stack/spack-stack-2.2.0` |
| Bootstrap mirror | `/apps/contrib/spack-stack/bootstrap-mirror` |
| Source mirror | `/apps/contrib/spack-stack/source-cache` |
| Binary cache | `/apps/contrib/spack-stack/build-cache` |
| Cargo (Rust) mirror | `/apps/contrib/spack-stack/cargo-mirror` |

The source mirror and binary cache paths come from `configs/sites/tier1/hercules/mirrors.yaml`.

## 1. System prerequisites

No system changes (sudo) are needed on Hercules. The compilers, MPI and `git-lfs` are
already installed on the system, and the site configuration uses them as externals.

The compilers and MPI libraries are system installs under `/apps/spack-managed-x86_64_v3-v1.0`
(see `packages_oneapi-2025.3.1.yaml` and `packages_gcc-14.2.0.yaml`). The `intel-oneapi-compilers`
external uses `/apps/contrib/spack-stack/installs/oneapi-2025.3.1` as its prefix, and the compiler
executables (`icx`, `icpx`, `ifx`) from the system install.

## 2. Clone spack-stack 2.2.0

Start from a clean shell, preferably a new login. Leave any conda environment, and make sure no
Python or conda paths and no active Spack environment are left:

```bash
conda deactivate 2>/dev/null; conda deactivate 2>/dev/null
module purge
echo $PATH | tr ':' '\n' | grep -iE "conda|python"   # expect no output
env | grep -iE "^CONDA|^SPACK_ENV"                   # expect no output

cd /apps/contrib/spack-stack
git clone --recurse-submodules -b release/2.2 https://github.com/JCSDA/spack-stack.git spack-stack-2.2.0

cd /apps/contrib/spack-stack/spack-stack-2.2.0
umask 0022
source setup.sh
```

The top-level `setup.sh` recognizes the host name and also sources
`configs/sites/tier1/hercules/setup.sh`. That script runs `module --force purge`, then loads
`spack-managed-x86-64_v3/v1.0` (the system compilers and MPI under
`/apps/spack-managed-x86_64_v3-v1.0`) and `git-lfs`, which several package recipes need.

## 3. Fix GDAL's `LD_LIBRARY_PATH` (before concretizing and installing)

Make this change right after cloning, before section 5.

The builtin `gdal` recipe (`setup_run_environment`) adds the lib directory of **every** link
dependency of gdal to `LD_LIBRARY_PATH`. These include curl, openssl, sqlite, libxml2, proj, hdf5,
netcdf-c and others. This affects the gdal build, and later the generated `gdal` module and every
module that loads it, which then put Spack libraries in front of the system ones. That can break
system tools (`ssh`, `git`, `curl`) and load the wrong library at run time.

The block only exists so that `spack test run gdal+python` works, so comment it out:

```bash
cd /apps/contrib/spack-stack/spack-stack-2.2.0
GDAL_PY=repos/builtin/repos/spack_repo/builtin/packages/gdal/package.py

sed -i '/`spack test run gdal+python` requires/,/env.prepend_path("LD_LIBRARY_PATH"/ s/^\(\s*\)\(\S\)/\1# \2/' ${GDAL_PY}

# Check: the libs/LD_LIBRARY_PATH lines must now start with "#"
grep -n -A10 "def setup_run_environment" ${GDAL_PY}
```

Notes:

- This is a local change to the `repos/builtin` submodule. Repeat it in every new clone until the
  recipe is fixed upstream.
- Spack includes the recipe in each package's hash, so this edit changes the hash of gdal and of
  everything that depends on it. Edit before running `spack concretize` in pass 1 (section 5),
  and keep the edit for pass 2 (section 6). Otherwise the final environment won't match the
  binary cache. If an environment was concretized before the edit, concretize it again with
  `spack concretize --force --fresh`.

## 4. Shared bootstrap mirror (once per bootstrap KEY)

All spack-stack clones on the system share one bootstrap mirror (clingo, gnupg, patchelf). Each
spack release gets its own metadata folder, named by `KEY`:

```bash
cd ${SPACK_STACK_DIR}
BOOT=/apps/contrib/spack-stack/bootstrap-mirror
KEY=$(sed -n 's|^BINARY_TARBALL = ".*/download/\([^/]*\)/.*|\1|p' spack/lib/spack/spack/cmd/bootstrap.py)-$(cat spack/share/spack/bootstrap/github-actions-v2/{clingo,gnupg,patchelf}.json | sha256sum | cut -c1-8)
echo "BOOT=${BOOT}  KEY=${KEY}"       # expect KEY=v2.2-f22c166f

# Rust packages need a cargo home on a shared file system
export SPACK_CARGO_HOME=/apps/contrib/spack-stack/cargo-mirror
mkdir -p ${SPACK_CARGO_HOME}
```

### 4.1 Check what's already there

```bash
ls ${BOOT} ${BOOT}/metadata 2>/dev/null
```

- `${BOOT}/metadata/${KEY}/` exists: another install already created it. Skip to section 5.
- Only an untagged `metadata/{sources,binaries}` exists: leave it alone, because older environments
  may point to it. Continue with 4.2.
- Nothing exists: continue with 4.2.

### 4.2 Create the bootstrap mirror in a temporary folder (no environment active)

```bash
spack env status                      # should say no active environment
TMP=${PWD}/tmp-bootstrap-mirror
rm -rf ${TMP}
spack bootstrap mirror --binary-packages ${TMP} 2>&1 | tee log.bootstrap-mirror.001
```

A new temporary folder avoids "blobs already exists" errors. It also leaves the shared mirror
untouched if this step fails.

### 4.3 Merge it into the shared mirror, with metadata in the tagged folder

```bash
mkdir -p ${BOOT}/bootstrap_cache ${BOOT}/metadata/${KEY}
rsync -a ${TMP}/bootstrap_cache/ ${BOOT}/bootstrap_cache/
rsync -a ${TMP}/metadata/        ${BOOT}/metadata/${KEY}/

# The relative url (../../bootstrap_cache) breaks one level deeper, so make it absolute
sed -i "s|url: \.\./\.\./bootstrap_cache|url: ${BOOT}/bootstrap_cache|" \
    ${BOOT}/metadata/${KEY}/{sources,binaries}/metadata.yaml
grep -H "url:" ${BOOT}/metadata/${KEY}/*/metadata.yaml
#   -> both lines: /apps/contrib/spack-stack/bootstrap-mirror/bootstrap_cache

rm -rf ${TMP}
spack buildcache update-index ${BOOT}/bootstrap_cache
rm -vf spack/etc/spack/packages.yaml  # remove the compilers/packages the mirror step detected

find ${BOOT} -type d -exec chmod a+rx {} +
find ${BOOT} -type f -exec chmod a+r {} +
```

Use `rsync -a` **without** `--delete`. `bootstrap_cache/` is shared and its files are stored by
checksum and name, so new files are only added and the entries older releases rely on stay in place.
Expected result:

```text
${BOOT}/bootstrap_cache/
${BOOT}/metadata/v2.2-f22c166f/sources/metadata.yaml
${BOOT}/metadata/v2.2-f22c166f/binaries/{metadata.yaml,clingo.json,gnupg.json,patchelf.json}
```

For a later spack-stack release, repeat this section in the new clone. If the new `KEY` is
different, a new `metadata/<KEY>/` folder is created next to the old one and the old environments
keep working. If it is the same, 4.1 sends you straight to section 5.

## 5. Pass 1: build from source (`ue-<compiler>-build`)

Repeat this section for each compiler:

```bash
COMPILER="oneapi-2025.3.1"     # then again with: COMPILER="gcc-14.2.0"
```

### 5.1 Create and activate the build environment

```bash
cd ${SPACK_STACK_DIR}
ENVNAME="ue-${COMPILER}-build"
ENV=${SPACK_STACK_DIR}/envs/${ENVNAME}

spack stack create env --name=${ENVNAME} --site=hercules --compiler=${COMPILER} \
    --template=unified-dev --dir=envs --treat-warnings-as-errors 2>&1 | tee log.${ENVNAME}.create.001
spack env activate -p envs/${ENVNAME}
echo "BOOT=${BOOT}  KEY=${KEY}"       # both must still be set (see section 4)
```

### 5.2 Register the bootstrap mirror in the environment

```bash
spack bootstrap list | grep -A3 "local-"
# If local-sources / local-binaries are already listed, remove them first, because add refuses
# existing names (and remove errors out if the name doesn't exist):
#   spack bootstrap remove local-sources
#   spack bootstrap remove local-binaries

spack bootstrap add --trust local-sources  ${BOOT}/metadata/${KEY}/sources
spack bootstrap add --trust local-binaries ${BOOT}/metadata/${KEY}/binaries

spack config get bootstrap | grep metadata   # both entries under .../metadata/v2.2-f22c166f/
spack bootstrap list | head                   # local-binaries and local-sources at the top, trusted
spack bootstrap now 2>&1 | tee ${ENV}/log.bootstrap.001
spack bootstrap status
```

Run the `add` commands with the environment active, so they go into its `spack.yaml`. Without an
active environment, they go into a shared scope that every environment uses. `spack bootstrap now`
should report clingo, gnupg and patchelf coming from `local-binaries`, not from GitHub or a source
build.

### 5.3 Concretize, then fill the source and cargo mirrors

```bash
spack mirror list                     # local-source, local-binary
spack config add config:install_tree:padded_length:200
spack concretize --force --fresh 2>&1 | tee ${ENV}/log.concretize.001

SRC=$(spack mirror list | grep local-source | awk '{print $NF}' | sed 's|^file://||')
BIN=$(spack mirror list | grep local-binary | awk '{print $NF}' | sed 's|^file://||')
echo "SRC=${SRC}  BIN=${BIN}"

spack mirror create -a -d ${SRC} 2>&1 | tee ${ENV}/log.mirror-create.001

export SPACK_CARGO_HOME=/apps/contrib/spack-stack/cargo-mirror
export CARGO_HTTP_MULTIPLEXING=false CARGO_HTTP_TIMEOUT=600 \
       CARGO_HTTP_LOW_SPEED_LIMIT=1 CARGO_HTTP_LOW_SPEED_TIMEOUT=600 CARGO_NET_RETRY=10
cd ${SPACK_STACK_DIR}
./util/fetch_cargo_deps.py 2>&1 | tee ${ENV}/log.fetch-cargo-deps.001
```

To start over in an environment that was installed before, remove the old install first:
`rm -rf ${ENV}/install ${ENV}/modules`.

### 5.4 Install

Check before installing (environment active):

```bash
spack env status                                   # ue-<compiler>-build
spack mirror list                                  # local-source / local-binary point to SRC / BIN
spack config get config | grep padded_length       # padded_length: 200
spack config get bootstrap | grep metadata         # .../metadata/v2.2-f22c166f/...
grep -n "LD_LIBRARY_PATH" ${SPACK_STACK_DIR}/repos/builtin/repos/spack_repo/builtin/packages/gdal/package.py   # commented out (section 3)
git -C ${SPACK_STACK_DIR}/repos/builtin status --short    # gdal modified
```

Run the install in the background so it keeps going if you log out:

```bash
cd ${SPACK_STACK_DIR}
export CARGO_NET_OFFLINE=true         # use the cached Rust crates

nohup bash -c "
  date > ${ENV}/log.install.start.1
  spack install --verbose --no-cache --jobs=8
  rc=\$?
  date > ${ENV}/log.install.end.1
  echo \"exit status: \$rc\" >> ${ENV}/log.install.end.1
" > ${ENV}/log.install.001 2>&1 &

tail -f ${ENV}/log.install.001          # Ctrl+C stops watching, not the install
```

If pass 1 has to be run again in a new build environment (for example `ue-oneapi-2025.3.1-build2`
after changing the site config), and packages from the earlier attempt are already in the binary
cache, run `spack install --verbose --jobs=8` without `--no-cache`. Spack then takes unchanged
packages from the cache and builds only the rest.

### 5.5 Push to the mirrors and generate modules

```bash
cat ${ENV}/log.install.end.1                         # exit status: 0
spack env status
spack mirror create -a -d ${SRC} 2>&1 | tee ${ENV}/log.mirror-create.002
spack buildcache push --unsigned --update-index ${BIN} 2>&1 | tee ${ENV}/log.buildcache-push.001
spack module lmod refresh --delete-tree -y 2>&1 | tee ${ENV}/log.lmod-refresh.001
spack stack setup-meta-modules 2>&1 | tee ${ENV}/log.setup-meta-modules.001
spack env deactivate
```

## 6. Pass 2: install the final environment from the binary cache (`ue-<compiler>`)

You may now log in from a new terminal, so that no settings from pass 1 are left in the shell.
Repeat this section for each compiler.

### 6.1 Create the environment and register the bootstrap mirror

```bash
conda deactivate 2>/dev/null; conda deactivate 2>/dev/null
module purge
echo $PATH | tr ':' '\n' | grep -iE "conda|python"   # expect no output
env | grep -iE "^CONDA|^SPACK_ENV"                   # expect no output

cd /apps/contrib/spack-stack/spack-stack-2.2.0
umask 0022
source setup.sh

COMPILER="oneapi-2025.3.1"     # then again with: COMPILER="gcc-14.2.0"
ENVNAME="ue-${COMPILER}"
ENV=${SPACK_STACK_DIR}/envs/${ENVNAME}

spack stack create env --name=${ENVNAME} --site=hercules --compiler=${COMPILER} \
    --template=unified-dev --dir=envs --treat-warnings-as-errors 2>&1 | tee log.${ENVNAME}.create.001

BOOT=/apps/contrib/spack-stack/bootstrap-mirror
KEY=$(sed -n 's|^BINARY_TARBALL = ".*/download/\([^/]*\)/.*|\1|p' spack/lib/spack/spack/cmd/bootstrap.py)-$(cat spack/share/spack/bootstrap/github-actions-v2/{clingo,gnupg,patchelf}.json | sha256sum | cut -c1-8)
echo "BOOT=${BOOT}  KEY=${KEY}"       # expect KEY=v2.2-f22c166f

spack env activate -p envs/${ENVNAME}
spack bootstrap list | grep -A3 "local-"     # remove existing local-* entries first, as in 5.2
spack bootstrap add --trust local-sources  ${BOOT}/metadata/${KEY}/sources
spack bootstrap add --trust local-binaries ${BOOT}/metadata/${KEY}/binaries
spack config get bootstrap | grep metadata
spack bootstrap now 2>&1 | tee ${ENV}/log.bootstrap.001
spack bootstrap status
```

Check that the GDAL fix from section 3 is still in place (`git -C repos/builtin status --short`).

### 6.2 Concretize and install from the binary cache only

```bash
spack mirror list
spack config add config:install_tree:padded_length:200
spack concretize --force --fresh 2>&1 | tee ${ENV}/log.concretize.001
spack find -c                         # what is concretized / to be installed

nohup bash -c "
  date > ${ENV}/log.install.start.1
  spack install --use-buildcache only --include-build-deps --no-check-signature --jobs=8
  rc=\$?
  date > ${ENV}/log.install.end.1
  echo \"exit status: \$rc\" >> ${ENV}/log.install.end.1
" > ${ENV}/log.install.001 2>&1 &

tail -f ${ENV}/log.install.001
```

Nothing is compiled in this pass. If the binary cache is missing any package, the install fails
with `--use-buildcache only`. That usually means the concretization differs from pass 1. Check that
both environments were created from the same clone, with the same site config and the same fixes (section 3).

### 6.3 Generate modules

```bash
cat ${ENV}/log.install.end.1                         # exit status: 0
spack module lmod refresh --delete-tree -y 2>&1 | tee ${ENV}/log.lmod-refresh.001
spack stack setup-meta-modules 2>&1 | tee ${ENV}/log.setup-meta-modules.001
spack find -c -L > ${ENV}/spack.find.c.L_${COMPILER}.txt   # record of what was installed
spack env deactivate
```

## 7. Test the installation

The system compiler and MPI modules that `stack-*` loads (from
`/apps/spack-managed-x86_64_v3-v1.0`) put their own module directories at the top of `MODULEPATH`.
Some of those directories have modules with the same name and version as spack-stack's (for example
`netcdf-c/4.9.2`), and Lmod then loads the system copy. After loading the `stack-*` modules, run
`module use` again on the spack-stack compiler and MPI directories (compiler first, then MPI) to move
them back to the top.

### 7.1 ue-oneapi-2025.3.1

```bash
module purge
module use /apps/contrib/spack-stack/spack-stack-2.2.0/envs/ue-oneapi-2025.3.1/modules/Core
module load stack-intel-oneapi-compilers/2025.3.1
module load stack-intel-oneapi-mpi/2021.17
module use /apps/contrib/spack-stack/spack-stack-2.2.0/envs/ue-oneapi-2025.3.1/modules/intel-oneapi-compilers/2025.3.1
module use /apps/contrib/spack-stack/spack-stack-2.2.0/envs/ue-oneapi-2025.3.1/modules/intel-oneapi-mpi/2021.17/intel-oneapi-compilers/2025.3.1
module load jasper libpng netcdf-c netcdf-fortran parallelio esmf fms bacio crtm g2 g2tmpl ip w3emc gftl-shared mapl nemsio sfcio sigio w3nco wrf-io wgrib2 scotch kokkos arborx
module list
```

### 7.2 ue-gcc-14.2.0

```bash
module purge
module use /apps/contrib/spack-stack/spack-stack-2.2.0/envs/ue-gcc-14.2.0/modules/Core
module load stack-gcc/14.2.0
module load stack-openmpi/4.1.6
module use /apps/contrib/spack-stack/spack-stack-2.2.0/envs/ue-gcc-14.2.0/modules/gcc/14.2.0
module use /apps/contrib/spack-stack/spack-stack-2.2.0/envs/ue-gcc-14.2.0/modules/openmpi/4.1.6/gcc/14.2.0
module load jasper libpng netcdf-c netcdf-fortran parallelio esmf fms bacio crtm g2 g2tmpl ip w3emc gftl-shared mapl nemsio sfcio sigio w3nco wrf-io wgrib2 scotch kokkos arborx
module list
```

Check that the spack-stack copies were loaded (either environment):

```bash
echo $MODULEPATH | tr ':' '\n' | head -3   # spack-stack MPI and compiler directories at the top
module avail netcdf-c                       # (L) is under /apps/contrib/spack-stack/...
```

### 7.3 Check GDAL (either environment)

```bash
# LD_LIBRARY_PATH should only gain gdal's own lib directory
echo $LD_LIBRARY_PATH | tr ':' '\n' > /tmp/ldp.before
module load gdal
echo $LD_LIBRARY_PATH | tr ':' '\n' | grep -vxF -f /tmp/ldp.before
gdalinfo --version
ssh -V && git --version          # system tools still work with gdal loaded
```
