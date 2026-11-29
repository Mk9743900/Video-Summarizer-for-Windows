#!/usr/bin/env bash
set -euo pipefail

APP_PATH="dist/VideoSummarizer.app"
DMG_STAGING="dist/dmg_staging"
OUT_DIR="release"
DMG_PATH="${OUT_DIR}/VideoSummarizer.dmg"

if [ ! -d "${APP_PATH}" ]; then
  echo "Error: ${APP_PATH} not found. Run PyInstaller first."
  exit 1
fi

rm -rf "${DMG_STAGING}" "${OUT_DIR}"
mkdir -p "${DMG_STAGING}" "${OUT_DIR}"

cp -R "${APP_PATH}" "${DMG_STAGING}/"
ln -s /Applications "${DMG_STAGING}/Applications"

hdiutil create \
  -volname "Video Summarizer" \
  -srcfolder "${DMG_STAGING}" \
  -ov -format UDZO \
  "${DMG_PATH}"

echo "Created ${DMG_PATH}"
