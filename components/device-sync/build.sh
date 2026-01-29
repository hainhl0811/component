set -e

VERSION=${1:-"1.0.0"}
COMPONENT_NAME="com.vsf.DeviceSyncComponent"
# Use $(pwd) to get the absolute path so zip doesn't get lost
ROOT_DIR=$(pwd)
ARTIFACTS_STAGE_DIR="${ROOT_DIR}/artifacts/${COMPONENT_NAME}/${VERSION}"
ARTIFACT_NAME="artifacts.zip"
TEMP_BUILD_DIR="${ROOT_DIR}/temp_build"
BUCKET_NAME="greengrass-component-dev"
COMPONENT_AUTHOR="VSF"

echo "===================================="
echo "Building ${COMPONENT_NAME} v${VERSION}"
echo "===================================="

# Clean up previous builds
rm -rf artifacts temp_build "recipe-${VERSION}.yaml"
mkdir -p "${ARTIFACTS_STAGE_DIR}"
mkdir -p "${TEMP_BUILD_DIR}"

# 1. Copy files to a flat temporary directory
echo "Staging files..."
cp src/*.py "${TEMP_BUILD_DIR}/"

# Copy VERSION.txt if it exists
if [ -f "VERSION.txt" ]; then
  cp VERSION.txt "${TEMP_BUILD_DIR}/"
  echo "✓ VERSION.txt included in build"
  cat VERSION.txt
fi

# Ensure requirements.txt exists before copying
if [ ! -f "requirements.txt" ]; then
  echo "ERROR: requirements.txt not found in root directory!"
  exit 1
fi
cp requirements.txt "${TEMP_BUILD_DIR}/"

# Verify requirements.txt was copied
if [ ! -f "${TEMP_BUILD_DIR}/requirements.txt" ]; then
  echo "ERROR: Failed to copy requirements.txt to build directory!"
  exit 1
fi
echo "✓ requirements.txt copied successfully"

# List all files in temp build directory for verification
echo "Files staged for ZIP:"
ls -la "${TEMP_BUILD_DIR}/"

# Verify main.py contains the new code
echo "Verifying main.py contains new code..."
if ! grep -q "WITH IoT Core" "${TEMP_BUILD_DIR}/main.py"; then
  echo "WARNING: main.py doesn't contain 'WITH IoT Core' - new code may not be included!"
  echo "First 20 lines of main.py:"
  head -20 "${TEMP_BUILD_DIR}/main.py"
  echo ""
  echo "Searching for version markers:"
  grep -i "version\|iot core\|publish" "${TEMP_BUILD_DIR}/main.py" | head -5
else
  echo "✓ Verified main.py contains new code markers (WITH IoT Core)"
fi

# 2. Generate the recipe
echo "Generating recipe..."
sed \
  -e "s|{COMPONENT_NAME}|${COMPONENT_NAME}|g" \
  -e "s|{COMPONENT_VERSION}|${VERSION}|g" \
  -e "s|{COMPONENT_AUTHOR}|${COMPONENT_AUTHOR}|g" \
  -e "s|{BUCKET_NAME}|${BUCKET_NAME}|g" \
  recipe.yaml > "recipe-${VERSION}.yaml"

# 3. Create the ZIP using the absolute path for the output
echo "Creating artifact ZIP..."
(
  cd "${TEMP_BUILD_DIR}"
  zip -r "${ARTIFACTS_STAGE_DIR}/${ARTIFACT_NAME}" .
)

# Verify requirements.txt is in the ZIP
echo "Verifying ZIP contents..."
ZIP_CONTENTS=$(unzip -l "${ARTIFACTS_STAGE_DIR}/${ARTIFACT_NAME}")
if ! echo "$ZIP_CONTENTS" | grep -q "requirements.txt"; then
  echo "ERROR: requirements.txt not found in ZIP archive!"
  echo "ZIP contents:"
  echo "$ZIP_CONTENTS"
  exit 1
fi
echo "✓ Verified requirements.txt is in ZIP archive"
echo "ZIP contents:"
echo "$ZIP_CONTENTS"

# Extract and verify ZIP structure (test extraction)
TEST_EXTRACT_DIR="${ROOT_DIR}/test_extract_$$"
mkdir -p "${TEST_EXTRACT_DIR}"
unzip -q "${ARTIFACTS_STAGE_DIR}/${ARTIFACT_NAME}" -d "${TEST_EXTRACT_DIR}"
if [ ! -f "${TEST_EXTRACT_DIR}/requirements.txt" ]; then
  echo "ERROR: requirements.txt not found after extracting ZIP!"
  echo "Extracted files:"
  ls -la "${TEST_EXTRACT_DIR}/"
  rm -rf "${TEST_EXTRACT_DIR}"
  exit 1
fi
echo "✓ Verified requirements.txt exists in extracted ZIP"

# Verify main.py in ZIP has new code
if ! grep -q "WITH IoT Core" "${TEST_EXTRACT_DIR}/main.py"; then
  echo "ERROR: main.py in ZIP doesn't contain 'WITH IoT Core' marker!"
  echo "This means the new code wasn't included in the build!"
  echo "Checking what's actually in the file:"
  grep -i "version\|iot\|publish" "${TEST_EXTRACT_DIR}/main.py" | head -5
  rm -rf "${TEST_EXTRACT_DIR}"
  exit 1
fi
echo "✓ Verified main.py in ZIP contains new code (WITH IoT Core)"
rm -rf "${TEST_EXTRACT_DIR}"

# Clean up temporary staging area
rm -rf "${TEMP_BUILD_DIR}"

echo "===================================="
echo "✅ Build complete!"
echo "Artifact: ${ARTIFACTS_STAGE_DIR}/${ARTIFACT_NAME}"
echo "Recipe: recipe-${VERSION}.yaml"
echo ""
echo "Step 1: Upload to S3"
echo "aws s3 cp ${ARTIFACTS_STAGE_DIR}/${ARTIFACT_NAME} \\"
echo "  s3://${BUCKET_NAME}/${COMPONENT_NAME}/${VERSION}/${ARTIFACT_NAME}"
echo ""
echo "Step 2: Create Component Version"
echo "aws greengrassv2 create-component-version \\"
echo "  --inline-recipe fileb://recipe-${VERSION}.yaml"
echo "===================================="