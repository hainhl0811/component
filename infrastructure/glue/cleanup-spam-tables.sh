#!/bin/bash
# Fix Glue table spam issue - Clean up and disable crawlers
# Plan: Use manual tables with partition projection (no crawlers)
# This script:
# 1. Cleans up spam tables (device_sync and incidents)
# 2. Disables crawlers (we use manual tables instead)
# 3. Provides instructions for manual table setup

REGION="ap-southeast-1"
ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
DB_NAME="vsf_dynamodb_s3"

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

echo "=========================================="
echo "Fix Glue Table Spam - Cleanup & Disable"
echo "=========================================="
echo ""
echo "Plan: Use manual tables with partition projection (no crawlers)"
echo ""
echo "This will:"
echo "  1. Clean up spam tables (device_sync_01769042283218_*, etc.)"
echo "  2. Disable crawlers (we use manual tables instead)"
echo ""
echo "Region: ${REGION}"
echo "Database: ${DB_NAME}"
echo ""

# ========================================
# Step 1: Clean up spam tables
# ========================================
echo "Step 1: Cleaning up spam tables..."
echo "-----------------------------------"

# Function to clean spam tables for a prefix
cleanup_spam_tables() {
    local PREFIX=$1
    local KEEP_TABLES=$2
    
    local ALL_TABLES=$(aws glue get-tables --database-name "${DB_NAME}" --region "${REGION}" \
        --query "TableList[?starts_with(Name, \`${PREFIX}\`)].Name" --output text 2>/dev/null || echo "")
    
    if [ -z "${ALL_TABLES}" ]; then
        echo "  No ${PREFIX} tables found"
        echo "COUNT:0"
        return
    fi
    
    # Convert to array
    local TABLES_ARRAY=(${ALL_TABLES})
    local SPAM_TABLES=()
    
    # Filter out tables to keep
    for table in "${TABLES_ARRAY[@]}"; do
        local IS_KEEP=false
        for keep in ${KEEP_TABLES}; do
            if [ "${table}" == "${keep}" ]; then
                IS_KEEP=true
                break
            fi
        done
        if [ "${IS_KEEP}" == "false" ]; then
            SPAM_TABLES+=("${table}")
        fi
    done
    
    local SPAM_COUNT=${#SPAM_TABLES[@]}
    echo "COUNT:${SPAM_COUNT}"
    
    if [ ${SPAM_COUNT} -eq 0 ]; then
        echo "  No spam tables to delete"
        return
    fi
    
    echo "  Found ${SPAM_COUNT} spam table(s) to delete"
    
    # Delete tables in parallel batches (20 at a time for speed)
    local BATCH_SIZE=20
    local DELETED=0
    
    for ((i=0; i<${#SPAM_TABLES[@]}; i+=BATCH_SIZE)); do
        local BATCH=("${SPAM_TABLES[@]:i:BATCH_SIZE}")
        local PIDS=()
        
        for table in "${BATCH[@]}"; do
            (
                aws glue delete-table \
                    --database-name "${DB_NAME}" \
                    --name "${table}" \
                    --region "${REGION}" > /dev/null 2>&1
            ) &
            PIDS+=($!)
        done
        
        # Wait for batch to complete
        for pid in "${PIDS[@]}"; do
            wait $pid
            DELETED=$((DELETED + 1))
        done
        
        echo "  Deleted ${DELETED}/${SPAM_COUNT} table(s)..."
    done
    
    echo -e "  ${GREEN}✅ Deleted ${SPAM_COUNT} spam table(s)${NC}"
}

# Clean device_sync spam tables
echo "Cleaning device_sync spam tables..."
DEVICE_SYNC_COUNT=$(cleanup_spam_tables "device_sync_" "device_sync_raw device_sync" | grep "COUNT:" | cut -d: -f2)
echo ""

# Clean incidents spam tables
echo "Cleaning incidents spam tables..."
INCIDENTS_COUNT=$(cleanup_spam_tables "incidents_" "incidents_raw incidents" | grep "COUNT:" | cut -d: -f2)
echo ""

echo "-----------------------------------"
echo "✅ Spam table cleanup complete"
echo ""

# ========================================
# Step 2: Disable crawlers
# ========================================
echo "Step 2: Disabling crawlers..."
echo "-----------------------------------"

disable_crawler() {
    local CRAWLER_NAME=$1
    if aws glue get-crawler --name "${CRAWLER_NAME}" --region "${REGION}" > /dev/null 2>&1; then
        echo "  Disabling crawler: ${CRAWLER_NAME}..."
        aws glue update-crawler \
            --name "${CRAWLER_NAME}" \
            --schedule "" \
            --region "${REGION}" > /dev/null 2>&1
        
        if [ $? -eq 0 ]; then
            echo -e "  ${GREEN}✅ Disabled crawler: ${CRAWLER_NAME}${NC}"
        else
            echo -e "  ${YELLOW}⚠️  Failed to disable crawler: ${CRAWLER_NAME}${NC}"
        fi
    else
        echo "  ℹ️  Crawler not found: ${CRAWLER_NAME}"
    fi
}

disable_crawler "vsf-device-sync-s3-crawler"
disable_crawler "vsf-incidents-s3-crawler"

echo ""
echo "-----------------------------------"
echo "✅ Crawler disable complete"
echo ""

# ========================================
# Summary
# ========================================
echo ""
echo "=========================================="
echo "Summary"
echo "=========================================="
echo ""
echo -e "${GREEN}✅ Cleaned up spam tables${NC}"
echo "   - device_sync_: ${DEVICE_SYNC_COUNT} table(s) deleted"
echo "   - incidents_: ${INCIDENTS_COUNT} table(s) deleted"
echo ""
echo -e "${GREEN}✅ Disabled crawlers${NC}"
echo "   - Crawlers will no longer create new tables automatically"
echo ""
echo "=========================================="
echo "Next Steps"
echo "=========================================="
echo ""
echo "1. Use manual Athena tables with partition projection:"
echo "   - Edit create-athena-tables.sql"
echo "   - Replace bucket name: vsf-dynamodb-export-037776138283"
echo "   - Run SQL in Athena Query Editor"
echo ""
echo "2. Manual tables automatically discover new exports:"
echo "   - No crawlers needed"
echo "   - No table spam"
echo "   - Partition projection handles date-based paths"
echo ""
echo "3. Query data in Athena:"
echo "   SELECT * FROM vsf_dynamodb_s3.device_sync LIMIT 10;"
echo "   SELECT * FROM vsf_dynamodb_s3.incidents LIMIT 10;"
echo ""
echo "=========================================="
