import os

# Tests never download real schedules in the background.
os.environ["PRELOAD_SCHEDULES"] = "false"
