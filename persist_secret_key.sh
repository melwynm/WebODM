#!/bin/bash
# Keeps the secret key with the media files, because the program folder is
# replaced when WebODM is rebuilt. A new key logs everybody out.
cd "$(dirname "$0")"

key=webodm/secret_key.py
saved=app/media/.secret_key.py

if [ -s "$saved" ]; then
    cp "$saved" "$key"
elif [ -s "$key" ] && [ -d app/media ]; then
    (umask 077; cp "$key" "$saved.tmp" && mv "$saved.tmp" "$saved")
fi
