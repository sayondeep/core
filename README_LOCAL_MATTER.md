# Using Local Matter Wheels with Home Assistant Core

This guide explains how to set up Home Assistant Core to use locally built Matter SDK wheels instead of PyPI packages.

## Prerequisites

1. **Python 3.14.2 or later** - Home Assistant Core requires Python 3.14.2+. The script will automatically detect and use `python3.14` if available, or check that your default `python3` meets the requirement.

2. **Build dependencies** - Some Python packages require system build tools. Install them:
   ```bash
   # On Debian/Ubuntu:
   sudo apt-get update && sudo apt-get install -y autoconf build-essential pkg-config

   # On Fedora/RHEL:
   sudo dnf install -y autoconf gcc pkg-config
   ```

3. Build the Matter SDK wheels using the `chip-wheels` repository:
   ```bash
   cd /path/to/chip-wheels
   ./build_local.sh
   ```

3. Ensure the wheels are built in:
   ```
   chip-wheels/connectedhomeip/out/controller/python/
   ```

## Setup Options

### Option 1: Fresh Setup with Local Wheels (Recommended)

Use this when creating a new virtual environment:

```bash
cd /path/to/core
script/setup_with_local_matter.sh
```

This script will:
- Create a new virtual environment (if needed)
- Install local Matter wheels (`home-assistant-matter-*`)
- Install local `python-matter-server` client (if available)
- Run the standard Home Assistant Core bootstrap

**Custom paths:**
```bash
# Specify custom wheel directory
script/setup_with_local_matter.sh /path/to/wheels

# Specify custom wheel directory and python-matter-server directory
script/setup_with_local_matter.sh /path/to/wheels /path/to/python-matter-server
```

### Option 2: Update Existing Environment

If you've already set up Home Assistant Core and just want to update the wheels:

```bash
cd /path/to/core
source .venv/bin/activate  # or activate your venv
script/install_local_matter_wheels.sh
```

**Custom paths:**
```bash
# Specify custom wheel directory
script/install_local_matter_wheels.sh /path/to/wheels

# Specify custom wheel directory and python-matter-server directory
script/install_local_matter_wheels.sh /path/to/wheels /path/to/python-matter-server
```

## Verification

After setup, verify that local wheels are being used:

```bash
# Check installed packages
pip list | grep -E "(matter|chip)"

# Test matter namespace
python3 -c "from matter.clusters import Objects; print('✓ matter namespace works')"

# Test matter_server client
python3 -c "import matter_server.client; print('✓ matter_server client works')"
```

You should see:
- `home-assistant-matter-clusters` (not `home-assistant-chip-clusters`)
- `home-assistant-matter-core` (not `home-assistant-chip-core`)
- `python-matter-server` (not `matter-python-client`)

## What Gets Installed

The scripts install:

1. **Local Matter SDK wheels:**
   - `home-assistant-matter-clusters-*.whl` - Cluster definitions
   - `home-assistant-matter-core-*.whl` - Core SDK bindings
   - `home-assistant-matter-repl-*.whl` - REPL tools (optional)

2. **Wheel dependencies:**
   - `construct`, `aenum`, `dacite`, `deprecation`, `ecdsa`, `pyyaml`, `rich`

3. **Local python-matter-server client:**
   - Installed in editable mode from your local `python-matter-server` repository

## Troubleshooting

### Build Dependency Errors

If you get errors like `autoconf: not found` or `gcc: not found`:
1. Install the required build dependencies:
   ```bash
   # On Debian/Ubuntu:
   sudo apt-get update && sudo apt-get install -y autoconf build-essential pkg-config

   # On Fedora/RHEL:
   sudo dnf install -y autoconf gcc pkg-config
   ```
2. Re-run the setup script: `script/setup_with_local_matter.sh`

### Python Version Errors

If you get an error about Python version requirements:
1. Check your Python version: `python3 --version` or `python3.14 --version`
2. Ensure Python 3.14.2+ is installed and available
3. The script will automatically use `python3.14` if available, or verify your default `python3` meets requirements

### Wheels Not Found

If you get an error about wheels not being found:
1. Verify the wheels exist: `ls /path/to/chip-wheels/connectedhomeip/out/controller/python/*.whl`
2. Specify the correct path: `script/setup_with_local_matter.sh /correct/path/to/wheels`

### Import Errors

If you get `ModuleNotFoundError: No module named 'matter'`:
1. Ensure the virtual environment is activated: `source .venv/bin/activate`
2. Verify wheels are installed: `pip list | grep matter`
3. Re-run the install script: `script/install_local_matter_wheels.sh`

### PyPI Packages Still Installed

If you see `home-assistant-chip-*` packages:
1. Uninstall them: `pip uninstall home-assistant-chip-clusters home-assistant-chip-core`
2. Re-run the install script: `script/install_local_matter_wheels.sh`

## Notes

- The scripts use `--no-deps` when installing wheels to prevent pip from trying to install PyPI versions
- The local `python-matter-server` client is installed in editable mode (`-e`), so changes to the source code are immediately available
- When you rebuild the Matter SDK wheels, just re-run `script/install_local_matter_wheels.sh` to update
