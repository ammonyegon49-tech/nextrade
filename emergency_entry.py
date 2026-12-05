import os
if os.getenv("EMERGENCY_LOCKDOWN", "false").lower() == "true":
    from emergency_lockdown import app
else:
    from main import app
