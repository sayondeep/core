#!/usr/bin/env bash
# Setup Home Assistant Core with local Matter wheels
# This script ensures local Matter wheels are installed instead of PyPI packages

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$PROJECT_ROOT"

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# Default wheel directory (relative to chip-wheels repo)
WHEEL_DIR="${1:-../chip-wheels/connectedhomeip/out/controller/python}"

echo -e "${GREEN}Setting up Home Assistant Core with local Matter wheels...${NC}"
echo ""

# Detect required Python version from pyproject.toml
if [ -f "pyproject.toml" ]; then
    REQUIRED_PYTHON=$(grep -E "^requires-python" pyproject.toml | sed -E 's/.*=.*"([^"]+)".*/\1/' | head -1)
    if [ -n "$REQUIRED_PYTHON" ]; then
        echo -e "${YELLOW}Home Assistant Core requires: Python ${REQUIRED_PYTHON}${NC}"
    fi
fi

# Find the best Python version to use
PYTHON_CMD="python3"
if [ -x "$(command -v python3.14)" ]; then
    PYTHON_VERSION=$(python3.14 --version 2>&1 | grep -oE '[0-9]+\.[0-9]+\.[0-9]+')
    if [ -n "$PYTHON_VERSION" ]; then
        # Check if version meets requirement (>=3.14.2)
        if python3.14 -c "import sys; exit(0 if sys.version_info >= (3, 14, 2) else 1)" 2>/dev/null; then
            PYTHON_CMD="python3.14"
            echo -e "${GREEN}Using Python ${PYTHON_VERSION}${NC}"
        fi
    fi
fi

# Fallback check
if [ "$PYTHON_CMD" = "python3" ]; then
    CURRENT_VERSION=$(python3 --version 2>&1 | grep -oE '[0-9]+\.[0-9]+\.[0-9]+')
    echo -e "${YELLOW}Using Python ${CURRENT_VERSION} (checking if it meets requirements)...${NC}"
    if ! python3 -c "import sys; exit(0 if sys.version_info >= (3, 14, 2) else 1)" 2>/dev/null; then
        echo -e "${RED}Error: Python 3.14.2+ is required but found Python ${CURRENT_VERSION}${NC}"
        echo -e "${YELLOW}Please install Python 3.14.2 or later, or use python3.14 if available${NC}"
        exit 1
    fi
fi

# Check if wheel directory exists
if [ ! -d "$WHEEL_DIR" ]; then
    echo -e "${RED}Error: Wheel directory not found: ${WHEEL_DIR}${NC}"
    echo -e "${YELLOW}Please build the wheels first using chip-wheels/build_local.sh${NC}"
    echo -e "${YELLOW}Or specify the wheel directory as the first argument:${NC}"
    echo "  $0 /path/to/wheels"
    exit 1
fi

# Create or activate virtual environment
if [ ! -n "$VIRTUAL_ENV" ]; then
    if [ -x "$(command -v uv)" ]; then
        echo -e "${YELLOW}Creating virtual environment with uv using ${PYTHON_CMD}...${NC}"
        uv venv .venv --python "$PYTHON_CMD"
    else
        echo -e "${YELLOW}Creating virtual environment with ${PYTHON_CMD}...${NC}"
        "$PYTHON_CMD" -m venv .venv
    fi
    source .venv/bin/activate
else
    echo -e "${GREEN}Using existing virtual environment: $VIRTUAL_ENV${NC}"
fi

# Install uv if not available
if ! [ -x "$(command -v uv)" ]; then
    echo -e "${YELLOW}Installing uv...${NC}"
    "$PYTHON_CMD" -m pip install uv
fi

# Find the latest wheels (in case there are multiple builds)
CLUSTERS_WHEEL=$(ls -t "$WHEEL_DIR"/home_assistant_matter_clusters-*.whl 2>/dev/null | head -1)
CORE_WHEEL=$(ls -t "$WHEEL_DIR"/home_assistant_matter_core-*.whl 2>/dev/null | head -1)
REPL_WHEEL=$(ls -t "$WHEEL_DIR"/home_assistant_matter_repl-*.whl 2>/dev/null | head -1)

if [ -z "$CLUSTERS_WHEEL" ] || [ -z "$CORE_WHEEL" ]; then
    echo -e "${RED}Error: Required wheels not found in ${WHEEL_DIR}${NC}"
    echo -e "${YELLOW}Expected files:${NC}"
    echo "  - home_assistant_matter_clusters-*.whl"
    echo "  - home_assistant_matter_core-*.whl"
    exit 1
fi

echo -e "${GREEN}Installing local Matter wheels...${NC}"
echo ""

# Uninstall old PyPI packages if they exist
echo -e "${YELLOW}Removing old PyPI packages (if present)...${NC}"
pip uninstall -y home-assistant-chip-clusters home-assistant-chip-core matter-python-client 2>/dev/null || true

# Install wheel dependencies first (required by the wheels)
echo -e "${YELLOW}Installing wheel dependencies...${NC}"
uv pip install construct aenum dacite deprecation ecdsa pyyaml rich --quiet

# Install local Matter wheels with --no-deps to prevent PyPI lookups
echo -e "${YELLOW}Installing local Matter wheels...${NC}"
uv pip install --no-deps --force-reinstall "$CLUSTERS_WHEEL" "$CORE_WHEEL" --quiet

if [ -n "$REPL_WHEEL" ]; then
    echo -e "${YELLOW}Installing Matter REPL wheel...${NC}"
    uv pip install --no-deps --force-reinstall "$REPL_WHEEL" --quiet
fi

# Install local python-matter-server client (if available)
PYTHON_MATTER_SERVER_DIR="${2:-../python-matter-server}"
if [ -d "$PYTHON_MATTER_SERVER_DIR" ]; then
    echo -e "${YELLOW}Installing local python-matter-server client...${NC}"
    cd "$PYTHON_MATTER_SERVER_DIR"
    uv pip install -e . --no-deps --quiet
    cd "$PROJECT_ROOT"
else
    echo -e "${YELLOW}Note: python-matter-server directory not found, skipping client installation${NC}"
    echo -e "${YELLOW}  (PyPI matter-python-client will be installed during bootstrap)${NC}"
fi

echo ""
echo -e "${GREEN}Local Matter wheels installed successfully!${NC}"
echo ""
echo -e "${YELLOW}Installed packages:${NC}"
pip list | grep -E "(matter|chip)" || echo "  (none found)"

echo ""
echo -e "${GREEN}Checking for build dependencies...${NC}"

# Check for common build tools required by some Python packages
MISSING_DEPS=()
if ! command -v autoconf &> /dev/null; then
    MISSING_DEPS+=("autoconf")
fi
if ! command -v gcc &> /dev/null; then
    MISSING_DEPS+=("build-essential")
fi
if ! command -v pkg-config &> /dev/null; then
    MISSING_DEPS+=("pkg-config")
fi

if [ ${#MISSING_DEPS[@]} -gt 0 ]; then
    echo -e "${YELLOW}Warning: Some build dependencies may be missing:${NC}"
    for dep in "${MISSING_DEPS[@]}"; do
        echo "  - $dep"
    done
    echo ""
    echo -e "${YELLOW}Some Python packages (like dtlssocket) require these to build.${NC}"
    echo -e "${YELLOW}Install them with:${NC}"
    if command -v apt-get &> /dev/null; then
        echo "  sudo apt-get update && sudo apt-get install -y ${MISSING_DEPS[*]}"
    elif command -v yum &> /dev/null; then
        echo "  sudo yum install -y ${MISSING_DEPS[*]}"
    elif command -v dnf &> /dev/null; then
        echo "  sudo dnf install -y ${MISSING_DEPS[*]}"
    else
        echo "  (install ${MISSING_DEPS[*]} using your system's package manager)"
    fi
    echo ""
    read -p "Continue anyway? (y/N) " -n 1 -r
    echo
    if [[ ! $REPLY =~ ^[Yy]$ ]]; then
        echo -e "${YELLOW}Setup cancelled. Install dependencies and run the script again.${NC}"
        exit 1
    fi
fi

echo ""
echo -e "${GREEN}Running Home Assistant Core bootstrap...${NC}"
echo ""

# Run the standard bootstrap script
script/bootstrap

echo ""
echo -e "${GREEN}Setup complete!${NC}"
echo ""
echo -e "${YELLOW}To verify local wheels are being used:${NC}"
echo "  python3 -c \"from matter.clusters import Objects; print('✓ matter namespace works')\""
echo "  python3 -c \"import matter_server.client; print('✓ matter_server client works')\""
