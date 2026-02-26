# Quick Start Guide - Running Home Assistant Core

After completing the setup with local Matter wheels, here's how to run Home Assistant.

## Prerequisites Check

First, verify your setup:

```bash
# Activate the virtual environment
source .venv/bin/activate

# Verify Matter wheels are installed
python3 -c "from matter.clusters import Objects; print('✓ matter namespace works')"
python3 -c "import matter_server.client; print('✓ matter_server client works')"
```

## Step 1: Ensure Configuration Directory Exists

Home Assistant needs a configuration directory. The setup script should have created `config/`, but you can ensure it's set up:

```bash
cd /home/ubuntu/apps/core
source .venv/bin/activate
hass --script ensure_config -c config
```

This will create the basic configuration files if they don't exist.

## Step 2: Start the Matter Server (Required for Matter Integration)

Before starting Home Assistant, you need to run the Matter server:

```bash
# In a separate terminal, navigate to python-matter-server
cd /home/ubuntu/apps/python-matter-server
source .venv/bin/activate  # or .venv-test if using test environment

# Start the Matter server with dashboard
./scripts/start_with_dashboard.sh
```

Or start it without the dashboard:

```bash
python -m matter_server.server --storage-path ~/.matter_server --port 5580
```

The Matter server will be available at:
- WebSocket: `ws://localhost:5580/ws`
- Dashboard: `http://localhost:5580/` (if using dashboard)

## Step 3: Start Home Assistant Core

### Option 1: Using the `hass` command (if available)

```bash
cd /home/ubuntu/apps/core
source .venv/bin/activate
hass -c config
```

### Option 2: Using Python module (recommended)

```bash
cd /home/ubuntu/apps/core
source .venv/bin/activate
python3 -m homeassistant -c config
```

### Option 3: Using the server script

```bash
cd /home/ubuntu/apps/core
source .venv/bin/activate
script/server
```

## Step 4: Configure Matter Integration in Home Assistant

1. Open Home Assistant in your browser: `http://localhost:8123`
2. Complete the initial setup if this is your first run
3. Go to **Settings** → **Devices & Services** → **Add Integration**
4. Search for **Matter**
5. Enter the Matter server URL: `ws://localhost:5580/ws`
6. Complete the setup

## Running in the Background

To run Home Assistant in the background:

```bash
# Using nohup
nohup python3 -m homeassistant -c config > hass.log 2>&1 &

# Or using screen
screen -S hass
python3 -m homeassistant -c config
# Press Ctrl+A then D to detach

# Or using tmux
tmux new -s hass
python3 -m homeassistant -c config
# Press Ctrl+B then D to detach
```

## Useful Commands

### Check Home Assistant version
```bash
hass --version
# or
python3 -m homeassistant --version
```

### Run with verbose logging
```bash
python3 -m homeassistant -c config --verbose
```

### Run with debug mode
```bash
python3 -m homeassistant -c config --debug
```

### Check configuration
```bash
hass --script check_config -c config
```

## Troubleshooting

### Port 8123 already in use
If port 8123 is already in use, you can change it in `config/configuration.yaml`:
```yaml
http:
  server_port: 8124
```

### Matter server connection issues
- Ensure the Matter server is running before starting Home Assistant
- Check the WebSocket URL is correct: `ws://localhost:5580/ws`
- Verify the Matter server is accessible: `curl http://localhost:5580/`

### Import errors
If you see import errors related to Matter:
1. Verify the virtual environment is activated
2. Check that local wheels are installed: `pip list | grep matter`
3. Re-run: `script/install_local_matter_wheels.sh`

## Next Steps

1. **Add Matter devices**: Use the Matter integration to commission and control Matter devices
2. **Configure automations**: Set up automations in Home Assistant
3. **Add more integrations**: Explore the available integrations in Home Assistant

## Development Tips

- **Hot reload**: Home Assistant doesn't support hot reload. Restart after code changes
- **Logs**: Check `config/home-assistant.log` for detailed logs
- **Debug Matter**: Enable debug logging for Matter in `config/configuration.yaml`:
  ```yaml
  logger:
    default: info
    logs:
      homeassistant.components.matter: debug
      matter_server: debug
  ```
