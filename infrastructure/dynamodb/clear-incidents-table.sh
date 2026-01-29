#!/bin/bash
# Clear all items from the vsf-incidents DynamoDB table
# Usage: ./clear-incidents-table.sh [CONFIRM]
#   CONFIRM: Must be "yes" to actually delete (safety check)

TABLE_NAME="vsf-incidents"
REGION="ap-southeast-1"
CONFIRM="${1:-no}"

if [ "$CONFIRM" != "yes" ]; then
    echo "⚠️  WARNING: This will delete ALL items from ${TABLE_NAME}"
    echo ""
    echo "To confirm, run:"
    echo "  ./clear-incidents-table.sh yes"
    echo ""
    echo "Or to see how many items will be deleted first:"
    echo "  aws dynamodb scan --table-name ${TABLE_NAME} --region ${REGION} --select COUNT"
    exit 1
fi

echo "Clearing DynamoDB table: ${TABLE_NAME}"
echo ""

# Count items before deletion
ITEM_COUNT=$(aws dynamodb scan \
  --table-name "${TABLE_NAME}" \
  --region "${REGION}" \
  --select COUNT \
  --output text | awk '{print $2}')

echo "Found ${ITEM_COUNT} item(s) to delete"
echo ""

if [ "${ITEM_COUNT}" -eq 0 ]; then
    echo "Table is already empty."
    exit 0
fi

echo "Deleting items in batches..."
DELETED=0

# Delete items in batches (DynamoDB batch delete limit is 25 items)
while true; do
    # Get a batch of items (up to 25)
    ITEMS=$(aws dynamodb scan \
      --table-name "${TABLE_NAME}" \
      --region "${REGION}" \
      --max-items 25 \
      --output json)
    
    # Check if there are any items left
    ITEM_COUNT=$(echo "${ITEMS}" | jq '.Items | length')
    
    if [ "${ITEM_COUNT}" -eq 0 ]; then
        break
    fi
    
    # Build batch delete request
    DELETE_ITEMS=$(echo "${ITEMS}" | jq -c '{
        RequestItems: {
            "'"${TABLE_NAME}"'": [
                .Items[] | {
                    DeleteRequest: {
                        Key: {
                            site_id: .site_id,
                            incident_id: .incident_id
                        }
                    }
                }
            ]
        }
    }')
    
    # Execute batch delete
    aws dynamodb batch-write-item \
      --request-items "${DELETE_ITEMS}" \
      --region "${REGION}" \
      --output json > /dev/null
    
    DELETED=$((DELETED + ITEM_COUNT))
    echo "Deleted ${DELETED} item(s)..."
done

echo ""
echo "✅ Successfully deleted ${DELETED} item(s) from ${TABLE_NAME}"
echo ""
echo "Table is now empty. New incidents will be stored with resolution_status field."
