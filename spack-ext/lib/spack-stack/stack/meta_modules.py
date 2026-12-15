#!/usr/bin/env python3

import copy
import logging
import os
import re
import sys

import spack
import spack.environment as ev
from spack.provider_index import ProviderIndex

from spack.extensions.stack.common import ALIASES
from spack.extensions.stack.common import get_preferred_compiler

# logging.basicConfig(level=logging.INFO)
logging.basicConfig(format="%(message)s", level=logging.DEBUG)

# Get basic directory information
logging.info("Configuring basic directory information ...")
this_script_dir = os.path.realpath(os.path.split(__file__)[0])
base_dir = os.path.realpath(os.path.join(this_script_dir, ".."))
spack_dir = spack.paths.spack_root
logging.info("  ... script directory: {}".format(this_script_dir))
logging.info("  ... base directory: {}".format(base_dir))
logging.info("  ... spack directory: {}".format(spack_dir))

# Templates for creating compiler modules
COMPILER_TEMPLATES = {
    "lmod": os.path.join(this_script_dir, "templates/compiler.lua"),
    "tcl": os.path.join(this_script_dir, "templates/compiler"),
}
MPI_TEMPLATES = {
    "lmod": os.path.join(this_script_dir, "templates/mpi.lua"),
    "tcl": os.path.join(this_script_dir, "templates/mpi"),
}
VENV_TEMPLATES = {
    "lmod": os.path.join(this_script_dir, "templates/venv.lua"),
    "tcl": os.path.join(this_script_dir, "templates/venv"),
}
MODULE_FILE_EXTENSION = {
    "lmod": ".lua",
    "tcl": ""
}

SUBSTITUTES_TEMPLATE = {
    "MODULELOADS": "",
    "MODULEPATHS": "",
    "CC": "",
    "CXX": "",
    "F77": "",
    "FC": "",
    "COMPFLAGS": "",
    "ENVVARS": "",
    "MPICC": "",
    "MPICXX": "",
    "MPIF77": "",
    "MPIROOT": "",
    "VENV_NAME": "",
    "VENV_ROOT": "",
}


def setenv_command(module_choice, key, value):
    if module_choice == "lmod":
        return 'setenv("{}", "{}")\n'.format(key, value)
    else:
        return "setenv {{{}}} {{{}}}\n".format(key, value)


def unsetenv_command(module_choice, key, value):
    if module_choice == "lmod":
        return 'unsetenv("{}", "{}")\n'.format(key, value)
    else:
        return "unsetenv {{{}}} {{{}}}\n".format(key, value)


def append_path_command(module_choice, key, value):
    if module_choice == "lmod":
        return 'append_path("{}", "{}")\n'.format(key, value)
    else:
        return "append-path {{{}}} {{{}}}\n".format(key, value)


def prepend_path_command(module_choice, key, value):
    if module_choice == "lmod":
        return 'prepend_path("{}", "{}")\n'.format(key, value)
    else:
        return "prepend-path {{{}}} {{{}}}\n".format(key, value)


def envmod_command(module_choice, action, env_name, env_values):
    if action == "set":
        module_action = "setenv"
    elif action == "unset":
        module_action = "unsetenv"
    elif action == "append_path":
        module_action = "append_path" if module_choice == "lmod" else "append-path"
    elif action == "prepend_path":
        module_action = "prepend_path" if module_choice == "lmod" else "prepend-path"
    elif action == "remove_path":
        module_action = "remove_path" if module_choice == "lmod" else "remove-path"
    else:
        raise ValueError(
            "Unsupported environment modification action '{}' "
            "in extra_attributes:environment".format(action)
        )
    if module_choice == "lmod":
        if action == "unset":
            return f'{module_action}("{env_name}")\n'
        else:
            return f'{module_action}("{env_name}", "{env_values}")\n'
    else:
        if action == "unset":
            return f"{module_action} {{{env_name}}}\n"
        else:
            return f"{module_action} {{{env_name}}} {{{env_values}}}\n"


def module_load_command(module_choice, module):
    if module_choice == "lmod":
        return f"""if (mode() == "load" and not isloaded("{module}")) then
    load("{module}")
end\n"""
    else:
        return f"""if {{ [ module-info mode load ] && ![ is-loaded {module} ] }} {{
    module load {module}
}}\n"""


def modulepath_prepend_command(module_choice, modulepath):
    return envmod_command(module_choice, "prepend_path", "MODULEPATH", modulepath)


def substitute_config_vars(env, config_str):
    """
    Substitute spack-specific and environment variables that may be present
    in configuration files. See:
    https://spack.readthedocs.io/en/latest/configuration.html#config-file-variables
    """
    spack_vars = {
        "ENV": env.path,
        "SPACK": os.getenv("SPACK_ROOT"),
        "TEMPDIR": None,
        "USER": os.getenv("HOME"),
        "USER_CACHE_PATH": os.path.join(os.getenv("HOME"), ".spack"),
    }

    if config_str.startswith("~"):
        config_str = config_str.replace("~", os.getenv("HOME"))

    # Get var as it appears in the string (e.g. ${env}), and its name (e.g. env)
    matches = re.findall(r"(\$(\w+))|(\${(\w+)})", config_str)
    for match in matches:
        if match[0]:
            pair = (match[0], match[1])
        else:
            pair = (match[2], match[3])

        var_string = pair[0]
        var_name = pair[1].upper()

        sub_value = spack_vars[var_name] if spack_vars[var_name] else os.getenv(var_name)
        config_str = config_str.replace(var_string, sub_value)

    return config_str


def remove_compiler_prefices_from_tcl_modulefiles(modulepath, compiler_list, mpi_provider, module_choice):
    """Remove compiler and mpi prefices from tcl modulefiles in modulepath"""
    logging.info(f"  ... ... removing compiler/mpi prefices from tcl modulefiles in {modulepath}")
    module_replace_patterns = ["is-loaded", "module load", "depends-on"]
    # sed syntax differs on macOS
    if sys.platform == "darwin":
        sed_syntax_fix = "''"
    else:
        sed_syntax_fix = ""
    for root, ddir, files in os.walk(modulepath):
        for ffile in files:
            filepath = os.path.join(root, ffile)
            logging.debug(f"  ... ... ... {filepath}")
            for pattern in module_replace_patterns:
                for compiler in compiler_list:
                    # First, compiler-dependent modules
                    (compiler_name, compiler_version) = compiler.split("@")
                    # Module paths are short names for tcl modules
                    if module_choice == "lmod":
                        compiler_alias = compiler_name
                    else:
                        compiler_alias = ALIASES[compiler_name]
                    cmd = "sed -i {4} 's#{0} {1}/{2}/#{0} #g' {3}".format(
                        pattern, compiler_alias, compiler_version, filepath, sed_syntax_fix
                    )
                    status = os.system(cmd)
                    if not status == 0:
                        raise Exception(f"Error while calling '{cmd}'")
                    # If mpi_provider is not None, also do compiler+mpi-dependent modules
                    if not mpi_provider:
                        continue
                    # Module paths are short names for tcl modules
                    if module_choice == "lmod":
                        mpi_alias = mpi_provider.name
                    else:
                        mpi_alias = ALIASES[mpi_provider.name]
                    cmd = "sed -i {6} 's#{0} {1}/{2}/{3}/{4}/#{0} #g' {5}".format(
                        pattern,
                        mpi_alias,
                        mpi_provider.version,
                        compiler_alias,
                        compiler_version,
                        filepath,
                        sed_syntax_fix,
                    )
                    status = os.system(cmd)
                    if not status == 0:
                        raise Exception(f"Error while calling '{cmd}'")


def setup_meta_modules():
    """For an active environment, create meta-modules for the preferred
    compiler and the MPI provider (compiled with the preferred compiler).
    For tcl/tk environment modules, remove modulepath prefices from the
    spack-generated modules and implement a module hiearchy modeled after
    the lua/lmod modules."""

    # Return the active environment object or terminate with an error
    logging.info("Configuring active spack environment ...")
    env = spack.cmd.require_active_env("stack setup-meta-modules")
    env_dir = env.path
    logging.info("  ... environment directory: {}".format(env_dir))

    # Parse spack main config from environment
    logging.info("Parsing spack environment main config ...")
    main_config = spack.config.CONFIG.get("config")
    install_dir = substitute_config_vars(env, main_config["install_tree"]["root"])

    if not os.path.isabs(install_dir):
        install_dir = os.path.realpath(os.path.join(env_dir, install_dir))
    else:
        install_dir = os.path.realpath(install_dir)
    logging.info("  ... install directory: {}".format(install_dir))

    # Parse spack module config from environment
    logging.info("Parsing spack environment modules config ...")
    module_config = spack.config.CONFIG.get("modules")

    # Check which modules are used - tcl or lmod (can only be one)
    if len(module_config["default"]["enable"]) > 1:
        raise Exception("Can use either lmod or tcl modules, not both")
    module_choice = module_config["default"]["enable"][0]
    logging.info("  ... configured to use {} modules".format(module_choice))

    # Top-level module directory
    module_dir = substitute_config_vars(env, module_config["default"]["roots"][module_choice])
    if not os.path.isabs(module_dir):
        module_dir = os.path.realpath(os.path.join(env_dir, module_dir))
    else:
        module_dir = os.path.realpath(module_dir)
    logging.info(f"  ... module directory: {module_dir}")

    # Get all specs and determine compilers
    specs = env.all_specs()
    q = ProviderIndex(specs=specs, repository=spack.repo.PATH)

    c_providers = q.providers_for("c")
    cxx_providers = q.providers_for("cxx")
    fortran_providers = q.providers_for("fortran")
    compilers = list(set(c_providers + cxx_providers + fortran_providers))
    if not compilers:
        raise Exception("No compilers found")
    logging.info(f"  ... compilers: {compilers}")

    # To remove compiler prefices from tcl modulefiles, we need
    # a mock compiler "none@none" for external packages. We also
    # need this a list for lmod to check the core compiler, but we
    # don't need the mock compiler.
    if module_choice == "lmod":
        compiler_list = [x.name+"@"+str(x.version) for x in compilers]
    else:
        compiler_list = [x.name+"@"+str(x.version) for x in compilers] + ["none@none"]
    logging.debug(f"  ... compiler_list: {compiler_list}")

    # Core compilers is only a valid options for lmod
    if module_choice == "lmod":
        # Determine core compiler(s) and make sure they are not used
        core_compilers = module_config["default"][module_choice]["core_compilers"]
        logging.info("  ... core compilers: {}".format(core_compilers))
        # Check that none of the compilers used for the stack is a core compiler
        for core_compiler in core_compilers:
            if any(core_compiler in x for x in compiler_list):
                raise Exception("Not supported: spack-stack compilers in core compilers")

    # Determine the preferred compiler.
    preferred_compiler = get_preferred_compiler(spack.config)
    logging.info("  ... preferred compiler: {}".format(preferred_compiler))

    # Check that exactly one compiler spec matches the preferred compiler.
    preferred_compiler_specs = [c for c in compilers if c.name == preferred_compiler]
    if len(preferred_compiler_specs) != 1:
        raise Exception(f"Expected 1 preferred spec for '{preferred_compiler}'. Found "
                        f"{len(preferred_compiler_specs)} matching specs in:\n{compilers}")
    preferred_compiler_spec = preferred_compiler_specs[0]

    # Sort compilers so that the preferred compiler comes last; the MODULEPATHS
    # are prepended giving the preferred compiler the highest precedence.
    # Python sorts tuples lexicographically, and booleans are ordered as integers:
    # False == 0, True == 1
    compilers = sorted(compilers, key=lambda x: (x == preferred_compiler_spec, x))

    # Get mpi providers (currently only one mpi provider is supported)
    mpi_providers = q.providers_for("mpi")
    if len(mpi_providers)>1:
        raise Exception(f"Expected no or one MPI provider, but got {mpi_providers}")
    logging.info(f"  ... mpi_providers: {mpi_providers}")

    # To catch errors (invalid compilers, etc) we check that the number of written
    # stack-* meta modules matches what we expect: One module for the preferred
    # compiler, and (if applicable) one for each (currently one) MPI provider.
    number_of_meta_modules_expected = 1 + len(mpi_providers)
    number_of_meta_modules_written = 0

    # Prepare meta module directory
    logging.info("Preparing meta module directory ...")
    meta_module_dir = os.path.join(module_dir, "Core")
    if not os.path.isdir(meta_module_dir):
        os.mkdir(meta_module_dir)
    logging.info("  ... meta module directory : {}".format(meta_module_dir))

    # Create compiler modules
    logging.info("Creating compiler modules ...")

    # Collect and save modulepaths for the preferred compiler
    MODULEPATHS_SAVE = []

    # For tcl, append modulepath for external specs and for specs without
    # compiler dependencies; remove the compiler prefices from the moduless
    if module_choice == "tcl":
        modulepath_save = os.path.join(module_dir, "none", "none")
        if not os.path.isdir(modulepath_save):
            os.makedirs(modulepath_save)
        logging.info("  ... appending {} to MODULEPATHS_SAVE".format(modulepath_save))
        MODULEPATHS_SAVE.append(modulepath_save)
        remove_compiler_prefices_from_tcl_modulefiles(
            modulepath_save,
            compiler_list,
            mpi_provider = None,
            module_choice = module_choice
        )

    # Collect the modulepaths for all compilers.
    for compiler in compilers:
        logging.info(f"  ... configuring compiler {compiler.name}@{compiler.version}")

        # Module paths are short names for tcl modules
        if module_choice == "lmod":
            compiler_alias = compiler.name
        else:
            compiler_alias = ALIASES[compiler.name]

        modulepath_save = os.path.join(module_dir, compiler_alias, str(compiler.version))
        if not os.path.isdir(modulepath_save):
            os.makedirs(modulepath_save)
        logging.info("  ... ... appending {} to MODULEPATHS_SAVE".format(modulepath_save))
        MODULEPATHS_SAVE.append(modulepath_save)

        # For tcl modules remove the compiler prefices from the module contents
        if module_choice == "tcl":
            remove_compiler_prefices_from_tcl_modulefiles(
                modulepath_save,
                compiler_list,
                mpi_provider = None,
                module_choice = module_choice
            )

    # Create the meta module for the preferred compiler. This is done after the loop
    # above so that MODULEPATHS_SAVE holds the modulepaths for all compilers, and the
    # substitutes are kept so that we have access to them when we build the MPI meta
    # module.
    compiler = preferred_compiler_spec
    compiler_subs = SUBSTITUTES_TEMPLATE.copy()

    logging.info(
        "  ... configuring stack compiler {}@{}".format(compiler.name, compiler.version)
    )
    compiler_module_dir = os.path.join(meta_module_dir, "stack-" + compiler.name)
    compiler_module_file = os.path.join(
        compiler_module_dir, str(compiler.version) + MODULE_FILE_EXTENSION[module_choice]
    )
    # Save this for later use
    COMPILER_META_MODULE = f"stack-{compiler.name}/{str(compiler.version)}"

    if not compiler.external:
        raise Exception(f"spack-built compiler {compiler} not yet supported")

    # Use existing modules for external mpi providers; otherwise, use spack-built module
    if compiler.external and compiler.external_modules:
        for module in compiler.external_modules:
            compiler_subs["MODULELOADS"] += module_load_command(module_choice, module)
    else:
        module = "{}/{}".format(compiler.name, compiler.version)
        compiler_subs["MODULELOADS"] += module_load_command(module_choice, module)
    compiler_subs["MODULELOADS"] = compiler_subs["MODULELOADS"].rstrip("\n")
    logging.debug("  ... ... MODULELOADS: {}".format(compiler_subs["MODULELOADS"]))

    # Compiler environment variables; names are lowercase in spack
    compiler_subs["CC"] = compiler.extra_attributes.get("compilers", {}).get("c", "")
    compiler_subs["CXX"] = compiler.extra_attributes.get("compilers", {}).get("cxx", "")
    compiler_subs["F77"] = compiler.extra_attributes.get("compilers", {}).get("fortran", "")
    compiler_subs["FC"] = compiler.extra_attributes.get("compilers", {}).get("fortran", "")
    logging.debug("  ... ... CC  : {}".format(compiler_subs["CC"]))
    logging.debug("  ... ... CXX : {}".format(compiler_subs["CXX"]))
    logging.debug("  ... ... F77 : {}".format(compiler_subs["F77"]))
    logging.debug("  ... ... FC  : {}".format(compiler_subs["FC"]))

    # Compiler flags; names are lowercase in spack
    if "flags" in compiler.extra_attributes.keys():
        for flag_name in compiler.extra_attributes["flags"].keys():
            flag_values = compiler.extra_attributes["flags"][flag_name]
            compiler_subs["COMPFLAGS"] += setenv_command(
                module_choice, flag_name.upper(), flag_values
            )
    compiler_subs["COMPFLAGS"] = compiler_subs["COMPFLAGS"].rstrip("\n")
    logging.debug("  ... ... COMPFLAGS: {}".format(compiler_subs["COMPFLAGS"]))

    # MODULEPATH must be set before the module loads, https://github.com/JCSDA/spack-stack/issues/2144
    compiler_modulepaths = ""
    if "environment" in compiler.extra_attributes.keys():
        for action in compiler.extra_attributes["environment"].keys():
            for env_name in compiler.extra_attributes["environment"][action]:
                if action == "unset":
                    env_values = None
                else:
                    env_values = compiler.extra_attributes["environment"][action][env_name]
                command = envmod_command(
                    module_choice,
                    action,
                    env_name,
                    env_values
                )
                if env_name == "MODULEPATH":
                    compiler_modulepaths += command
                else:
                    compiler_subs["ENVVARS"] += command
    # https://github.com/JCSDA/spack-stack/issues/1903
    # Attempt to locate directory "compiler" in the same directory where
    # "icx" resides. If found, add it to PATH in the compiler module
    if compiler.name=="intel-oneapi-compilers":
        path_to_icx = os.path.dirname(compiler_subs["CC"])
        if os.path.isdir(os.path.join(path_to_icx, "compiler")):
            compiler_subs["ENVVARS"] +=  prepend_path_command(
                module_choice,
                "PATH",
                os.path.join(path_to_icx, "compiler"),
            )
    compiler_subs["ENVVARS"] = compiler_subs["ENVVARS"].rstrip("\n")
    logging.debug("  ... ... ENVVARS  : {}".format(compiler_subs["ENVVARS"]))

    # Spack compiler module hierarchy - append all saved modulepaths
    for modulepath in MODULEPATHS_SAVE:
        compiler_subs["MODULEPATHS"] += modulepath_prepend_command(module_choice, modulepath)
    compiler_subs["MODULEPATHS"] += compiler_modulepaths
    compiler_subs["MODULEPATHS"] = compiler_subs["MODULEPATHS"].rstrip("\n")
    logging.debug("  ... ... MODULEPATHS  : {}".format(compiler_subs["MODULEPATHS"]))

    # Read compiler template into module_content string
    with open(COMPILER_TEMPLATES[module_choice]) as f:
        module_content = f.read()

    # Substitute variables in module_content
    for key in compiler_subs.keys():
        module_content = module_content.replace("@{}@".format(key), compiler_subs[key])

    # Write compiler module
    if not os.path.isdir(compiler_module_dir):
        os.makedirs(compiler_module_dir)
    with open(compiler_module_file, "w") as f:
        f.write(module_content)
    logging.info("  ... writing {}".format(compiler_module_file))
    number_of_meta_modules_written += 1

    # Collect and save modulepaths for MPI with preferred compiler
    MODULEPATHS_SAVE = []

    # Create mpi modules - currently, only one mpi provider is allowed
    MPI_META_MODULE = None
    for mpi_provider in mpi_providers:

        if module_choice == "lmod":
            mpi_alias = mpi_provider.name
        else:
            mpi_alias = ALIASES[mpi_provider.name]

        # For tcl, append modulepath for external specs and for specs without
        # compiler dependencies; remove the compiler/mpi prefices from the moduless
        if module_choice == "tcl":

            modulepath_save = os.path.join(module_dir, mpi_alias, str(mpi_provider.version), "none", "none")
            if not os.path.isdir(modulepath_save):
                os.makedirs(modulepath_save)
            logging.info("  ... appending {} to MODULEPATHS_SAVE".format(modulepath_save))
            MODULEPATHS_SAVE.append(modulepath_save)
            remove_compiler_prefices_from_tcl_modulefiles(
                modulepath_save,
                compiler_list,
                mpi_provider = mpi_provider,
                module_choice = module_choice
            )

        # Collect the modulepaths for all compilers (preferred compiler last)
        for compiler in compilers:
            logging.info(
                "  ... configuring stack mpi library {}@{} for compiler {}@{}".format(
                    mpi_provider.name, mpi_provider.version, compiler.name, compiler.version
                )
            )

            # Module paths are short names for tcl modules
            if module_choice == "lmod":
                compiler_alias = compiler.name
            else:
                compiler_alias = ALIASES[compiler.name]

            # Spack mpi+compiler module hierarchy; note that the
            # lmod directory tree contains the 7-digit hash of
            # the MPI provider - the tcl tree does not.
            if module_choice == "lmod":
                mpi_version = str(mpi_provider.version) + "-" + mpi_provider.dag_hash(7)
            else:
                mpi_version = str(mpi_provider.version)
            modulepath_save = os.path.join(
                module_dir, mpi_alias, mpi_version, compiler_alias, str(compiler.version)
            )
            if not os.path.isdir(modulepath_save):
                os.makedirs(modulepath_save)
            logging.info("  ... ... appending {} to MODULEPATHS_SAVE".format(modulepath_save))
            MODULEPATHS_SAVE.append(modulepath_save)

            # For tcl modules remove the compiler/mpi prefices from the module contents
            if module_choice == "tcl":
                remove_compiler_prefices_from_tcl_modulefiles(
                    modulepath_save,
                    compiler_list,
                    mpi_provider = mpi_provider,
                    module_choice = module_choice
                )

        # Create the mpi meta module for the preferred compiler. This is done after the
        # loop above so that MODULEPATHS_SAVE holds the modulepaths for all compilers.
        compiler = preferred_compiler_spec

        # Module paths are short names for tcl modules
        if module_choice == "lmod":
            compiler_alias = compiler.name
        else:
            compiler_alias = ALIASES[compiler.name]

        # Path and name for mpi module file
        mpi_module_dir = os.path.join(
            module_dir, compiler_alias, str(compiler.version), "stack-" + mpi_provider.name
        )
        mpi_module_file = os.path.join(
            mpi_module_dir, str(mpi_provider.version).split("-")[0] + MODULE_FILE_EXTENSION[module_choice]
        )
        # Save this for later
        MPI_META_MODULE = f"stack-{mpi_provider.name}/{str(mpi_provider.version).split('-')[0]}"

        substitutes = SUBSTITUTES_TEMPLATE.copy()
        # Use existing modules for external mpi providers; otherwise, use spack-built module
        if mpi_provider.external and mpi_provider.external_modules:
            for module in mpi_provider.external_modules:
                substitutes["MODULELOADS"] += module_load_command(module_choice, module)
        else:
            module = "{}/{}".format(mpi_provider.name, mpi_provider.version)
            substitutes["MODULELOADS"] += module_load_command(module_choice, module)
        substitutes["MODULELOADS"] = substitutes["MODULELOADS"].rstrip("\n")
        logging.debug("  ... ... MODULELOADS: {}".format(substitutes["MODULELOADS"]))

        # Set mpi_ROOT, MPI_ROOT,  and other versions of it used by Cray
        substitutes["MPIROOT"] = setenv_command(module_choice, "mpi_ROOT", mpi_provider.prefix)
        substitutes["MPIROOT"] += setenv_command(module_choice, "MPI_ROOT", mpi_provider.prefix)
        substitutes["MPIROOT"] += setenv_command(module_choice, "MPI_HOME", mpi_provider.prefix)
        substitutes["MPIROOT"] += setenv_command(module_choice, "MPICH_DIR", mpi_provider.prefix)
        for line in substitutes["MPIROOT"].split('\n'):
            logging.debug("  ... ... MPIROOT: {}".format(line))

        # Compiler wrapper environment variables
        # Note: This doesn't return the correct names, see
        # https://github.com/JCSDA/spack-stack/pull/1782#discussion_r2401650644
        #substitutes["MPICC"] = mpi_provider.prefix.bin.mpicc
        #substitutes["MPICXX"] = mpi_provider.prefix.bin.mpicxx
        #substitutes["MPIF77"] = mpi_provider.prefix.bin.mpif77
        #substitutes["MPIF90"] = mpi_provider.prefix.bin.mpif90
        ## Special case when using intel-oneapi-compilers with ifort instead of ifx
        #if mpi_provider.name == "intel-oneapi-mpi" and compiler.name == "intel-oneapi-compilers" and \
        #        not "ifx" in compiler_subs["FC"] and "ifort" in compiler_subs["FC"]:
        #    substitutes["MPIF77"] = substitutes["MPIF77"].replace("mpiifx", "mpiifort")
        #    substitutes["MPIF90"] = substitutes["MPIF90"].replace("mpiifx", "mpiifort")
        if mpi_provider.name == "intel-oneapi-mpi" and compiler.name == "intel-oneapi-compilers":
            if os.path.exists(os.path.join(mpi_provider.prefix.bin, "mpiicx")):
                mpi_provider_prefix = mpi_provider.prefix.bin
            elif os.path.exists(os.path.join(mpi_provider.prefix, "mpi", str(mpi_provider.version), "bin", "mpiicx")):
                mpi_provider_prefix = os.path.join(mpi_provider.prefix, "mpi", str(mpi_provider.version), "bin")
            else:
                raise Exception("Unable to locate 'mpiicx'")
            substitutes["MPICC"]  = os.path.join(mpi_provider_prefix, "mpiicx")
            substitutes["MPICXX"] = os.path.join(mpi_provider_prefix, "mpiicpx")
            if "ifx" in compiler_subs["FC"] and not "ifort" in compiler_subs["FC"]:
                substitutes["MPIF77"] = os.path.join(mpi_provider_prefix, "mpiifx")
                substitutes["MPIF90"] = os.path.join(mpi_provider_prefix, "mpiifx")
            elif not "ifx" in compiler_subs["FC"] and "ifort" in compiler_subs["FC"]:
                substitutes["MPIF77"] = os.path.join(mpi_provider_prefix, "mpiifort")
                substitutes["MPIF90"] = os.path.join(mpi_provider_prefix, "mpiifort")
            else:
                raise Exception(f"For {mpi_provider.name}, cannot determine MPI wrapper from FC={compiler_subs['FC']}")
        elif mpi_provider.name == "intel-oneapi-mpi" and compiler.name == "intel-oneapi-compilers-classic":
            if os.path.exists(os.path.join(mpi_provider.prefix.bin, "mpiicc")):
                mpi_provider_prefix = mpi_provider.prefix.bin
            elif os.path.exists(os.path.join(mpi_provider.prefix, "mpi", str(mpi_provider.version), "bin", "mpiicc")):
                mpi_provider_prefix = os.path.join(mpi_provider.prefix, "mpi", str(mpi_provider.version), "bin")
            else:
                raise Exception("Unable to locate 'mpiicc'")
            substitutes["MPICC"]  = os.path.join(mpi_provider_prefix, "mpiicc")
            substitutes["MPICXX"] = os.path.join(mpi_provider_prefix, "mpiicpc")
            substitutes["MPIF77"] = os.path.join(mpi_provider_prefix, "mpiifort")
            substitutes["MPIF90"] = os.path.join(mpi_provider_prefix, "mpiifort")
        else:
            substitutes["MPICC"]  = os.path.join(mpi_provider.prefix.bin, "mpicc")
            substitutes["MPICXX"] = os.path.join(mpi_provider.prefix.bin, "mpic++")
            substitutes["MPIF77"] = os.path.join(mpi_provider.prefix.bin, "mpif77")
            substitutes["MPIF90"] = os.path.join(mpi_provider.prefix.bin, "mpif90")

        # Also set the direct compiler environment variables
        substitutes["CC"]  = compiler_subs["CC"]
        substitutes["CXX"] = compiler_subs["CXX"]
        substitutes["F77"] = compiler_subs["F77"]
        substitutes["FC"]  = compiler_subs["FC"]

        # Environment variables
        if "environment" in mpi_provider.extra_attributes.keys():
            for action in mpi_provider.extra_attributes["environment"].keys():
                for env_name in mpi_provider.extra_attributes["environment"][action]:
                    if action == "unset":
                        env_values = None
                    else:
                        env_values = mpi_provider.extra_attributes["environment"][action][env_name]
                    substitutes["ENVVARS"] += envmod_command(
                        module_choice,
                        action,
                        env_name,
                        env_values
                    )
        substitutes["ENVVARS"] = substitutes["ENVVARS"].rstrip("\n")
        logging.debug("  ... ... ENVVARS  : {}".format(substitutes["ENVVARS"]))

        # Spack mpi+compiler module hierarchy - append all saved modulepaths
        for modulepath in MODULEPATHS_SAVE:
            substitutes["MODULEPATHS"] += modulepath_prepend_command(module_choice, modulepath)
        substitutes["MODULEPATHS"] = substitutes["MODULEPATHS"].rstrip("\n")
        logging.debug("  ... ... MODULEPATHS  : {}".format(substitutes["MODULEPATHS"]))

        # Read mpi module template into module_content string
        with open(MPI_TEMPLATES[module_choice]) as f:
            module_content = f.read()

        # Substitute variables in module_content
        for key in substitutes.keys():
            module_content = module_content.replace(
                "@{}@".format(key), substitutes[key]
            )

        # Write mpi module
        if not os.path.isdir(mpi_module_dir):
            os.makedirs(mpi_module_dir)
        with open(mpi_module_file, "w") as f:
            f.write(module_content)
        logging.info("  ... writing {}".format(mpi_module_file))
        number_of_meta_modules_written += 1

    # Write stack virtual environment meta modules
    view_config = spack.config.CONFIG.get("view")
    # view: [true|false]
    if isinstance(view_config, bool):
        # view: true
        if view_config:
            view_config = {"default" : {"root": ".spack-env/view"}}
        # view: false
        else:
            view_config = {}
    # view is explicitly configured
    elif not isinstance(view_config, dict):
        raise Exception(f"Invalid environment view config {view_config}")
    number_of_meta_modules_expected += len(view_config.keys())

    for view_name, view_values in view_config.items():
        if not "root" in view_values.keys():
            raise Exception(f"View {view_name} is missing the 'root' attribute")
        if os.path.isabs(view_values["root"]):
            view_dir = view_values["root"]
        else:
            view_dir = os.path.join(env_dir, view_values["root"])

        venv_module_dir = os.path.join(meta_module_dir, "stack-venv")
        venv_module_file = os.path.join(venv_module_dir, view_name + MODULE_FILE_EXTENSION[module_choice])

        substitutes = SUBSTITUTES_TEMPLATE.copy()
        substitutes["VENV_NAME"] = view_name
        substitutes["VENV_ROOT"] = view_dir
        if COMPILER_META_MODULE:
            substitutes["MODULELOADS"] = module_load_command(module_choice, COMPILER_META_MODULE)
        if MPI_META_MODULE:
            substitutes["MODULELOADS"] += module_load_command(module_choice, MPI_META_MODULE)

        # Read venv template into module_content string
        with open(VENV_TEMPLATES[module_choice]) as f:
            module_content = f.read()

        # Substitute variables in module_content
        for key in substitutes.keys():
            module_content = module_content.replace(
                "@{}@".format(key), substitutes[key]
            )

        # Write venv module
        if not os.path.isdir(venv_module_dir):
            os.makedirs(venv_module_dir)
        with open(venv_module_file, "w") as f:
            f.write(module_content)
        logging.info("  ... writing {}".format(venv_module_file))
        number_of_meta_modules_written += 1

    if number_of_meta_modules_written == number_of_meta_modules_expected:
        logging.info("Metamodule generation completed successfully in {}".format(meta_module_dir))
    else:
        raise Exception("Metamodule generation NOT successful, check output (invalid compiler?)")
