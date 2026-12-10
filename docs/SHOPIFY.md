# Load Thrift for Good inventory into Shopify

The inventory app exports a Shopify draft for each available resale item. Use the item's full `ITM-…` reference as the SKU in Shopify. The transfer is manual, including stock and sales updates between the two systems.

## Sign in

1. Go to [Shopify Admin](https://admin.shopify.com/) and sign in with your Shopify account.
2. Select the Thrift for Good store if Shopify shows a store picker.
3. Open **Products**. If **Add product** or **Import** is unavailable, ask the store owner to check your product permissions.

## Load one item

1. In the Thrift for Good app, go to **Inventory** and open the item by name or reference. Confirm it is an **Available** resale item and the physical unit is in stock.
2. Check the item’s photos and description. For new stock, follow the [staff photo upload and AI walkthrough](WORKFLOW.md#generate-a-product-description-with-ai) while sorting. Click **Shopify draft** and open the downloaded JSON for reference. Open the item photo thumbnails and save the images from your browser. The JSON contains private photo filenames, so save the actual images separately.
3. Search Shopify **Products** for the full item SKU. Open the matching product if it already exists, or select **Add product** to create it.
4. Enter the title and a customer-facing description with condition, visible wear, and relevant details such as size, materials, or author. Add the brand as **Vendor** where applicable, choose a product type, and upload the photos in **Media**.
5. Enter the full `ITM-…` reference as the **SKU**. Confirm the store prices are in AED. Divide `asking_price_minor` by 100 to convert fils to dirhams. For example, `4500` is AED 45.00. If the draft has no price, use the approved selling price.
6. Enable inventory tracking, set the quantity to `1` at the Shopify location holding the item, and leave **Continue selling when out of stock** off.
7. Save as **Draft** and verify the photos, SKU, price, and location. When ready, set the product to **Active** and confirm availability on the intended sales channel. For a live online listing, update **Online listing → Change** on the inventory record.

[Shopify product instructions](https://help.shopify.com/en/manual/products/add-update-products/) · [Shopify inventory setup](https://help.shopify.com/en/manual/inventory-and-locations/setup/initial-inventory-setup)

## Load multiple items

1. Start with two or three available resale items. Open each inventory record and download its **Shopify draft**, or copy the product details from the item drawer. The inventory app exports drafts one item at a time.
2. Download [Shopify's sample product CSV](https://help.shopify.com/en/manual/products/import-export/using-csv). Open it in a spreadsheet, remove the example rows, and keep Shopify's column headers. Use one product row per physical item, even if the titles match.
3. Fill in the following columns for each item. Follow the sample's format for any option fields.

   | Shopify column | Value |
   | --- | --- |
   | `Title` | Inventory item name |
   | `URL handle` | Unique, stable handle such as `blue-linen-shirt-itm-abc123` |
   | `Description` | Public description, condition, and item details |
   | `Vendor` and `Type` | Brand if available, and item type |
   | `SKU` | Full item reference such as `ITM-ABC123` |
   | `Price` | Approved price as a number such as `45.00` |
   | `Status` | `draft` |
   | `Inventory tracker` | `shopify` |
   | `Continue selling when out of stock` | `deny` |
   | `Fulfillment service` | `manual` if Thrift for Good fulfills the item |
   | `Inventory quantity` | `1` for a single-location store. Set quantities after import for a multi-location store. |
   | `Product image URL` | Public HTTPS link to the product image, if importing photos with the CSV |

4. To import photos with the batch, upload saved item photos to **Content → Files** in Shopify and copy their links into `Product image URL`. Add a row per additional photo with the same URL handle and the next image link. You can also leave the image URLs blank and upload photos to each draft after importing. Include only product information and product photos.
5. Save as a UTF-8 CSV under 15 MB. Check for existing Shopify products by SKU. Shopify matches products by URL handle during import, so a new handle can create a duplicate for an item previously added under another handle. Keep the same handle for retries.
6. In Shopify, go to **Products → Import → Add file** and choose the product CSV. Leave **Overwrite products with matching handles** off for a batch of new products. Select **Upload and continue**, check the preview, and select **Import products**.
7. Verify the imported drafts. For multiple locations, set each product's quantity to `1` at the location holding it. For a large batch, use **Products → Inventory → Export** and export all inventory states for the relevant locations. Keep the identifiers and `On hand (current)` values, set `On hand (new)` to `1` for each item at the correct location, and upload it from **Products → Inventory → Import**. Confirm each physical unit is counted at only one location.
8. Check the SKU, photos, price, location, and physical availability, then activate the approved products on the intended channels. Repeat the process for the remaining items after verifying the trial batch.

[Shopify product CSV import](https://help.shopify.com/en/manual/products/import-export/import-products) · [Shopify inventory CSV import](https://help.shopify.com/en/manual/inventory-and-locations/setup/inventory-csv)

## Change a live listing and reconcile a sale

- To revise the product description, images, price or channel availability, find the product by its full item reference in the SKU field under **Products**. Edit the existing product, save, and verify the change on the storefront.
- When a listing goes live or is taken down, open the item in Thrift for Good and choose **Online listing → Change**. Confirm its stock location and save. The Thrift for Good record tracks listing status. Shopify controls storefront availability.
- For a manual sale, follow **Inventory → Record sale** in the [staff workflow](WORKFLOW.md#record-a-sale). If the item was also listed in Shopify, update Shopify availability promptly so the same unit cannot be purchased again. If your deployment uses Shopify POS, use that checkout workflow and reconcile by SKU.
