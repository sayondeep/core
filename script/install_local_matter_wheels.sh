#!/usr/bin/env bash
# Install local Matter wheels into existing Home Assistant Core virtual environment
# Use this script if you've already set up Home Assistant Core and just want to update the wheels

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

# Check if virtual environment is active
if [ ! -n "$VIRTUAL_ENV" ]; then
    if [ -d ".venv" ]; then
        echo -e "${YELLOW}Activating virtual environment...${NC}"
        source .venv/bin/activate
    else
        echo -e "${RED}Error: No virtual environment found!${NC}"
        echo -e "${YELLOW}Please run: script/setup_with_local_matter.sh${NC}"
        exit 1
    fi
fi

echo -e "${GREEN}Installing local Matter wheels into: $VIRTUAL_ENV${NC}"
echo ""

# Check if wheel directory exists
if [ ! -d "$WHEEL_DIR" ]; then
    echo -e "${RED}Error: Wheel directory not found: ${WHEEL_DIR}${NC}"
    echo -e "${YELLOW}Please build the wheels first using chip-wheels/build_local.sh${NC}"
    echo -e "${YELLOW}Or specify the wheel directory as the first argument:${NC}"
    echo "  $0 /path/to/wheels"
    exit 1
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

# Uninstall old PyPI packages if they exist
echo -e "${YELLOW}Removing old PyPI packages (if present)...${NC}"
pip uninstall -y home-assistant-chip-clusters home-assistant-chip-core matter-python-client 2>/dev/null || true

# Install wheel dependencies first (required by the wheels)
echo -e "${YELLOW}Installing wheel dependencies...${NC}"
if [ -x "$(command -v uv)" ]; then
    uv pip install construct aenum dacite deprecation ecdsa pyyaml rich --quiet
else
    pip install construct aenum dacite deprecation ecdsa pyyaml rich --quiet
fi

# Install local Matter wheels with --no-deps to prevent PyPI lookups
echo -e "${YELLOW}Installing local Matter wheels...${NC}"
if [ -x "$(command -v uv)" ]; then
    uv pip install --no-deps --force-reinstall "$CLUSTERS_WHEEL" "$CORE_WHEEL" --quiet
    if [ -n "$REPL_WHEEL" ]; then
        uv pip install --no-deps --force-reinstall "$REPL_WHEEL" --quiet
    fi
else
    pip install --no-deps --force-reinstall "$CLUSTERS_WHEEL" "$CORE_WHEEL" --quiet
    if [ -n "$REPL_WHEEL" ]; then
        pip install --no-deps --force-reinstall "$REPL_WHEEL" --quiet
    fi
fi

# Install local python-matter-server client (if available)
PYTHON_MATTER_SERVER_DIR="${2:-../python-matter-server}"
if [ -d "$PYTHON_MATTER_SERVER_DIR" ]; then
    echo -e "${YELLOW}Installing local python-matter-server client...${NC}"
    cd "$PYTHON_MATTER_SERVER_DIR"
    if [ -x "$(command -v uv)" ]; then
        uv pip install -e . --no-deps --quiet
    else
        pip install -e . --no-deps --quiet
    fi
    cd "$PROJECT_ROOT"
else
    echo -e "${YELLOW}Note: python-matter-server directory not found, skipping client installation${NC}"
fi

echo ""
echo -e "${GREEN}Local Matter wheels installed successfully!${NC}"
echo ""
echo -e "${YELLOW}Installed packages:${NC}"
pip list | grep -E "(matter|chip)" || echo "  (none found)"

echo ""
echo -e "${YELLOW}To verify:${NC}"
echo "  python3 -c \"from matter.clusters import Objects; print('✓ matter namespace works')\""
echo "  python3 -c \"import matter_server.client; print('✓ matter_server client works')\""
