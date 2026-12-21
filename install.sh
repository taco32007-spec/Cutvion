set -eu
sudo apt-get update
sudo apt-get install -y ffmpeg fonts-dejavu-core
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
