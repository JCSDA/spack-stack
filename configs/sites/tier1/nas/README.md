# How to Build **spack-stack** at NAS

This guide documents how to build **spack-stack** on NASA NAS systems. Use `util/gmao/batch_install.sh` for normal full-stack builds: it performs the internet-facing preparation on the login node and submits the offline install to PBS.

---

## Table of Contents

- [Overview](#overview)
- [Machines Required](#machines-required)
- [Clone spack-stack](#clone-spack-stack)
- [Obtain an Interactive Compute Node](#obtain-an-interactive-compute-node)
- [Setup spack-stack](#setup-spack-stack)
- [Using batch_install.sh (recommended)](#using-batch_installsh-recommended)
  - [Roles and modes](#roles-and-modes)
  - [The -H flag](#the--h-flag)
  - [The -e flag](#the--e-flag)
  - [The --datestamp and --suffix flags](#the---datestamp-and---suffix-flags)
  - [Environment names](#environment-names)
  - [Loading the stack](#loading-the-stack)
  - [Additional options reference](#additional-options-reference)
- [Create Environments](#create-environments)
  - [oneAPI - ifx Environment](#oneapi---ifx-environment)
  - [oneAPI - ifort Environment](#oneapi---ifort-environment)
  - [GCC Environment](#gcc-environment)
- [Activate the Environment](#activate-the-environment)
- [Concretize the Environment](#concretize-the-environment)
- [Create Source Cache (LOGIN NODE ONLY)](#create-source-cache-login-node-only)
- [Pre-Fetch Cargo Dependencies (LOGIN NODE ONLY)](#pre-fetch-cargo-dependencies-login-node-only)
- [Install Packages (COMPUTE NODE)](#install-packages-compute-node)
- [Update Module Files](#update-module-files)
- [Deactivate the Environment](#deactivate-the-environment)
- [Debugging Package Builds](#debugging-package-builds)
- [Deprecated: Legacy Three-Step Install](#deprecated-legacy-three-step-install)

---

## Overview

NAS login nodes and compute nodes have different constraints:

- **Login nodes**:
  - Have internet access
  - Limited to **2 processes**

- **Compute nodes** (Milan / Rome):
  - No internet access
  - Allow parallel builds

Use login nodes for setup steps that require internet access (e.g., concretization, mirroring sources, pre-fetching Cargo dependencies), then run installation on a compute node.

The install step itself is now a single compute-node command.

---

## Machines Required

You will need:

- **A login node**
  Used for setup steps that require internet access.

- **A Rome or Milan compute node**
  Used for package installation with higher parallelism.

---

## Clone spack-stack

Use the appropriate branch or tag:

```bash
git clone --recurse-submodules https://github.com/JCSDA/spack-stack.git -b spack-stack-2.1.0 spack-stack-2.1.0
```

---

## Obtain an Interactive Compute Node

NAS login nodes allow only **2 processes**, so use:

```bash
qsub -I -V -X -l select=1:ncpus=128:mpiprocs=128:model=mil_ait -q normal -l walltime=12:00:00 -W group_list=s1873 -m b -N Interactive
```

This gives a **Milan** compute node for up to 12 hours.

For a **Rome** node, change `model=mil_ait` to `model=rom_ait` and run the `qsub` command on a Rome-capable login node (e.g., `pfe25`).

---

## Setup spack-stack

Run on a **login node with internet**:

```bash
cd spack-stack-2.1.0
. setup.sh
```

---

## Using batch_install.sh (recommended)

Run the script from a NAS login node. It creates and concretizes the environments, populates required mirrors on the login node, and—with `-s`—submits the install to a PBS compute node. The generated PBS job exports the shared Cargo mirror and sets `CARGO_NET_OFFLINE=true`, so Rust builds do not try to access the network.

Start by checking the command that would run:

```bash
./util/gmao/batch_install.sh -r dev -m build -H nas -s -n
```

For a new environment or after a `spack` submodule bump, use `-u` once to populate the source, Cargo, and per-Spack-release bootstrap mirror metadata (`metadata/<tag>-<hash>/`) before the offline build job starts:

```bash
./util/gmao/batch_install.sh -r dev -m build -H nas -s -u
```

For a failed build or a later retry, retain the environment with `-e` and normally omit `-u`:

```bash
./util/gmao/batch_install.sh -r dev -m build -H nas -s -e
```

After the build cache is populated, generate usable Tcl module files with the install mode:

```bash
./util/gmao/batch_install.sh -r dev -m install -H nas -s -e
```

Use `-C oneapi@=2024.2.0` or `-C oneapi@=2025.3.0` to work on only one compiler environment. `-o` (or `--concretize-only`) stops after concretization, and `--help` displays all accepted options.

With `-s`, NAS requests one 120-task PBS node for eight hours; the script caps each package build at 24 jobs and normally permits two independent package builds. If the filesystem reports `OSError: [Errno 37] No locks available`, an exclusive recovery job may use `-L` (or `--disable-locks`): it creates a job-local Spack configuration with locking disabled and serializes package builds. Do not use `-L` while any other process can modify the same install tree.

The `-p`, `-q`, and `--constraint` options are Discover-specific and do not apply to NAS PBS jobs.

---

### Roles and modes

The script requires two key flags on every invocation:

- **`-r ROLE`** — either `dev` or `ops`
- **`-m MODE`** — either `build` or `install`

| Role + Mode | What it does |
|---|---|
| `-r dev -m build` | For SI Team developers with write access to the shared mirrors. Builds packages from source and writes results to the **default shared build cache**. |
| `-r dev -m install` | Installs packages from the shared build cache (no compilation) and generates module files. |
| `-r ops -m build` | For operational partners **without** write access to the shared mirrors. Builds packages and writes to a **custom build cache** specified with `-c BUILDCACHE_DIR`. Allows partners to maintain their own binary cache independently. |
| `-r ops -m install` | Installs packages from the shared build cache and generates module files. |

The `-m install` step is **required** to generate usable module files. A `-m build` run alone does not produce modules.

---

### The -H flag

Always pass `-H nas` explicitly on NAS. Without `-H`, the script autodetects the site from `$HOSTNAME`; explicit `-H` avoids any ambiguity.

---

### The -e flag

The `-e` flag tells the script to continue even if the environment directories already exist. Without it, the script exits with an error if any target environment directory is present.

- On the **very first run**, you do not need `-e` (the directories do not exist yet).
- On **every subsequent run** (rebuilds, retries, installs), you must pass `-e`.

---

### Environment names

The script creates one environment per compiler under `envs/` (relative to the repository root, unless overridden with `-d`):

| Mode | Environment names created |
|---|---|
| `build` | `ue-oneapi-2024.2.0-build`, `ue-oneapi-2025.3.0-build`, `ue-gcc-15.2.0-build`; with the `geos-dev` template, `ge-` equivalents (e.g. `ge-oneapi-2024.2.0-build`) |
| `install` | `ue-oneapi-2024.2.0`, `ue-oneapi-2025.3.0`, `ue-gcc-15.2.0`; with the `geos-dev` template, `ge-` equivalents (e.g. `ge-oneapi-2024.2.0`) |

The `ue-` prefix comes from the `unified-dev` template and `ge-` from `geos-dev`; both are built by default on this site. Use `-C` (comma-separated, e.g. `-C oneapi@=2024.2.0`) to select compilers and `-T` (comma-separated, e.g. `-T unified-dev`) to select templates.

---

### Loading the stack

After the `install` step completes, point your shell to the generated module files:

```bash
module use -a /path/to/spack-stack/envs/ue-oneapi-2024.2.0/install/modulefiles/Core
module load stack-intel-oneapi-compilers stack-intel-oneapi-mpi
```

Replace `ue-oneapi-2024.2.0` with the appropriate environment name for your compiler of choice.

---

### Additional options reference

| Flag | Description |
|---|---|
| `-c BUILDCACHE_DIR` | Use a custom build cache directory. Required with `-r ops -m build`. |
| `-d ENV_DIRS` | Override the default environment directory (default: `envs/` in the repo root). |
| `-C COMPILERS` | Comma-separated list of compilers to build (e.g., `oneapi@=2024.2.0,gcc@=15.2.0`). Overrides the site defaults. |
| `-T TEMPLATES` | Comma-separated list of templates to build (e.g., `geos-dev` or `unified-dev,geos-dev`). Overrides the host's default templates (`unified-dev` and `geos-dev`). |
| `-a ACCOUNT` | Override the PBS account (default: `s1873`). |
| `-o` / `--concretize-only` | Concretize environments and stop before installation. |
| `-n` | Dry run: print what would be executed. |
| `-L` / `--disable-locks` | Disable Spack install locks and serialize package installs for an isolated recovery run only. |
| `-t` | Run tests for specific third-party dependencies after installation (list hardcoded in `batch_install.sh`). |
| `-u` | Populate source, cargo, and per-Spack-release bootstrap mirror metadata (`metadata/<tag>-<hash>/`). Requires `-r dev -m build`. First run, `spack` bump, or cache refresh only. |
| `--datestamp` | Append `-YYYYMMDD` to environment names. Off by default. |
| `--suffix=LABEL` | Append `-LABEL` to environment names. Off by default. |
| `--with-ai` | Add `ai-env` (py-torch + `jedi-base-env`) to newly created environments. Expensive; off by default. |

---

### The --datestamp and --suffix flags

By default, environments are named `<prefix>-<compiler>-<version>` (e.g. `ge-gcc-15.3.0`). To build an environment that others may be using and that you are less likely to remove by accident, tag its name:

```bash
# Append today's date: ge-gcc-15.3.0-YYYYMMDD
./util/gmao/batch_install.sh -r dev -m build -H nas -s --datestamp

# Append a custom label: ge-gcc-15.3.0-swelltest
./util/gmao/batch_install.sh -r dev -m build -H nas -s --suffix=swelltest

# Both: ge-gcc-15.3.0-YYYYMMDD-swelltest
./util/gmao/batch_install.sh -r dev -m build -H nas -s --datestamp --suffix=swelltest
```

The tag is placed after any `-build` marker. A tagged environment is a separate directory, so it does not collide with untagged ones; use the same options together with `-e` to continue it.

To include py-torch (`ai-env`, which also brings in `jedi-base-env`) in a new environment, add `--with-ai`; it is expensive, so it is off by default:

```bash
./util/gmao/batch_install.sh -r dev -m build -H nas -s --with-ai --suffix=ai
```

Torch is heavy, so check first with a dry run (`-n`) and then concretize only (`-o`) before building:

```bash
./util/gmao/batch_install.sh -n -r dev -m build -H nas -s --with-ai --suffix=ai
./util/gmao/batch_install.sh -r dev -m build -H nas -s --with-ai --suffix=ai -o
```

`--with-ai` only applies to newly created environments, not ones continued with `-e`.

## Manual workflow (fallback)

The sections below describe the older manual workflow. Prefer `batch_install.sh` above for full-stack builds, especially when Rust packages are present.

---

## Create Environments

You only need to create each environment once.

### oneAPI - ifx Environment

```bash
spack stack create env --name ue-oneapi-2025.3.0 --template unified-dev --site nas --compiler=oneapi-2025.3.0
cd envs/ue-oneapi-2025.3.0
```

### oneAPI - ifort Environment

```bash
spack stack create env --name ue-oneapi-2024.2.0 --template unified-dev --site nas --compiler=oneapi-2024.2.0
cd envs/ue-oneapi-2024.2.0
```

### GCC Environment

```bash
spack stack create env --name ue-gcc-15.2.0 --template unified-dev --site nas --compiler=gcc-15.2.0
cd envs/ue-gcc-15.2.0
```

---

## Activate the Environment

```bash
spack env activate .
```

> **Important:** Run this in *every* terminal where you plan to run Spack commands.

---

## Concretize the Environment

Run on a **login node** (internet required for bootstrapping Clingo and other tools):

```bash
spack concretize 2>&1 | tee log.concretize ; bell
```

### Optional `bell` helper

```bash
bell() { tput bel ; printf "\nFinished at: " ; date; }
```

---

## Create Source Cache (LOGIN NODE ONLY)

This downloads all source tarballs for your environment:

```bash
spack mirror create -a -d /swbuild/gmao_SIteam/spack-stack/source-cache
```

> ⚠️ **Do not run this outside an activated environment.**
> Otherwise Spack will attempt to mirror **every** known package/version.

### If one source fails while updating the cache

The `-u` source-cache update mirrors many packages concurrently. If one reachable Git source fails to mirror, fetch that concrete spec serially on the login node instead of submitting an offline compute-node job without its source:

```bash
. ./setup.sh
spack -e envs/<build-environment> mirror create \
  -d /swbuild/gmao_SIteam/spack-stack/source-cache \
  <spec>
```

For example, `<spec>` can be `ioda-data@2.12.0`. After the command succeeds, resume `batch_install.sh` without `-u`. If the direct fetch also fails, investigate repository access or the package's source metadata before retrying.

---

## Pre-Fetch Cargo Dependencies (LOGIN NODE ONLY)

Rust packages frequently require network access during build. Pre-fetch their dependencies:

```bash
export SPACK_CARGO_HOME=/swbuild/gmao_SIteam/spack-stack/cargo-mirror
../../util/fetch_cargo_deps.py
```

> ⚠️ **Set `SPACK_CARGO_HOME` and `CARGO_NET_OFFLINE=true` on compute nodes** before running `spack install`.

---

## Install Packages (COMPUTE NODE)

Run installation on a **compute node**:

```bash
export SPACK_CARGO_HOME=/swbuild/gmao_SIteam/spack-stack/cargo-mirror
export CARGO_NET_OFFLINE=true
spack install -j 16 --verbose --fail-fast --show-log-on-error --no-check-signature 2>&1 | tee log.install ; bell
```

This replaces the former compute → login → compute install sequence.

> **Note:** You may need to re-run this command multiple times. Some builds fail intermittently but succeed on retry.

---

## Update Module Files

After installation completes, run:

```bash
spack module tcl refresh -y --delete-tree ; bell
spack stack setup-meta-modules
```

---

## Deactivate the Environment

```bash
spack env deactivate
```

---

## Debugging Package Builds

```bash
spack clean
spack stage <package>
spack build-env <package> -- bash --norc --noprofile
```

This drops you into a clean build environment with the package’s full compiler/runtime environment loaded.

---

## Deprecated: Legacy Three-Step Install

> ⚠️ **Deprecated:** Keep this only as historical reference. Prefer the single compute-node install above.

Older workflows used three stages:

1. Compute node: build dependencies for Rust-related Python packages and ecFlow.
2. `afe` login node: build `py-cryptography`, `py-maturin`, `py-rpds-py`, and `ecflow` with `-j 2`.
3. Compute node: run full `spack install` to finish remaining packages.

Typical commands were:

```bash
# Step 1 (compute node)
export SPACK_CARGO_HOME=/swbuild/gmao_SIteam/spack-stack/cargo-mirror
export CARGO_NET_OFFLINE=true
spack install -j 16 --verbose --fail-fast --show-log-on-error --no-check-signature \
  --only dependencies py-cryptography py-maturin py-rpds-py ecflow 2>&1 | tee log.install.deps-for-rust-and-ecflow ; bell

# Step 2 (afe login node)
export SPACK_CARGO_HOME=/swbuild/gmao_SIteam/spack-stack/cargo-mirror
spack install -j 2 -p 1 --verbose --fail-fast --show-log-on-error --no-check-signature \
  py-cryptography py-maturin py-rpds-py ecflow 2>&1 | tee log.install.rust-and-ecflow ; bell

# Step 3 (compute node)
export SPACK_CARGO_HOME=/swbuild/gmao_SIteam/spack-stack/cargo-mirror
export CARGO_NET_OFFLINE=true
spack install -j 16 --verbose --fail-fast --show-log-on-error --no-check-signature 2>&1 | tee log.install.after-cargo ; bell
```

---
