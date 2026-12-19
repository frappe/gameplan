#!/bin/bash
set -e

echo "Setting Up System Dependencies..."

# Redis comes from Ubuntu's own archive. The packages.redis.io repository this
# script used to add now answers 403. wkhtmltopdf is not installed: Gameplan
# renders no PDFs, and the focal .deb it came from needs libssl1.1, which current
# Ubuntu no longer ships.
sudo apt update
sudo apt install libcups2-dev redis mariadb-client
