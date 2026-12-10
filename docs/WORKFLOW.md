# User guide for donations, warehouse and inventory

Follow this guide for daily work in **Donations**, **Warehouse** and **Inventory**. For staff accounts, directories, causes and other Admin tools, use the [Admin guide](ADMIN.md).

## Open the workspace

Sign in with your staff account. Select **Try new layout** in the header, or tap the layout icon on a phone or in the Android app. The updated mobile layout puts **Donations**, **Warehouse**, and **Inventory** along the bottom. Use **Back to original** to return to the previous layout on that device.

| User walkthrough chapter | Time |
| --- | --- |
| Receive, print and dispatch a donation | 0:21 |
| Receive and sort the shirt in Warehouse | 0:45 |
| Generate the item description with AI | 1:19 |
| Resale pricing and the asking-price override | 2:14 |
| Print the product label and finish the donation | 2:54 |
| Track the original donation | 3:10 |
| Review photos and update the online listing | 3:19 |
| Record a sale and verify Sold status | 3:48 |

[Watch the User walkthrough](../artifacts/Thrift-for-Good-User-Walkthrough.mp4)

## The two-label rule

**Bag QR:** identifies the intake donation. Attach this before dispatching the bag.

**Item QR:** identifies one sorted physical item. Every item belongs to its original bag. Never reuse a bag code for several independent stock items.

Both labels contain a stable URL such as `https://your-server/track/<uuid>`, plus a short readable reference (`BAG-…` or `ITM-…`). The URL contains no donor identity. Scanning opens the record after staff sign-in. Reprinting a label does not create a new bag or item.

## Receive, label and dispatch a donation

1. Open **Donations** and choose **Receive donation**. Find the existing donor, enter the details for a new donor, or select **Anonymous donation**.
2. Choose the drop-off location, enter the number of bags or boxes, and confirm the donor declaration. Choose **Save & create bag label**.
3. Print and attach one copy of the bag label to each package. Select **Send to warehouse** when the donation leaves the shop.

```mermaid
flowchart TD
  A[Receive bag] --> B{Donor preference}
  B -->|Anonymous| C[Store no donor identity]
  B -->|Named| D[Save details and contact preference]
  C --> E[Create donation ID and print bag QR]
  D --> E
  E --> F[Attach label and send to warehouse]
  F --> G[Scan bag and receive at warehouse]
  G --> H[Create one record per physical item]
  H --> I[Choose category and capture required fields]
  I --> J[Print and attach unique item QR]
  J --> K{More items in bag?}
  K -->|Yes| H
  K -->|No| L[Finish bag]
```

Finishing a bag means all physical contents have been recorded. It does not mean every item has already been sold or processed. Staff are responsible for the physical count; the app prevents finishing a bag with no recorded items.

## Item routes

| Route | Required processor data | Next actions | Final stage |
| --- | --- | --- | --- |
| Re-sale / clothing | Item name, brand or **Brand not visible**, exactly 3 photos, condition, material composition or unreadable label, stock location, supporting cause | Move location, mark online listing, record sale | Sold |
| Re-sale / book | Title, author, condition, storage location, supporting cause; donor inherited from bag | Move location, mark online listing, record price/currency and optional customer | Sold |
| Re-sale / jewellery and ornaments | Item name, condition, location and cause; optional brand/maker and up to 3 photos; donor inherited from bag | Move location, mark online listing, record sale | Sold |
| Donate | Item type, recipient / place donated to | Confirm handover | Donated |
| Mend | Item type, workshop; optional repair note | Send to workshop → mark returned → re-sort | Determined by re-sort |
| Clean | Item type, laundry; optional care note | Send to laundry → mark returned → re-sort | Determined by re-sort |
| Dispose | Item type, appropriate disposal route | Confirm after physical disposal | Disposed |

Use the condition options offered for the item type. Priced standard resale stock requires **Excellent** condition. Items sorted as **Luxury pieces** also allow **Very good** or **Good**. Donor details come from the original donation.

All sale prices are in **AED**. The sale form has no international currency selection. In the Sorting Room and Inventory, **Active items** is the default view and hides sold, donated and disposed records. Tap **All items** to include them, **Sold items** to inspect sales, or choose a specific status in the dropdown. These controls only change what is displayed; original bag links, photos and activity histories remain available.

Clothes are the default item type. **Re-sale** offers clothing, books, ornaments, jewellery, shoes, bags, belts, scarves, watches and luxury pieces. Choose the route appropriate for the item. For clothing, enter percentages that total 100%, or select **Mix of materials / Other** and check **Composition cannot be read / No label** if the label is unreadable.

## Start with the physical bag

Tap **Bags to process**, **Being sorted**, or **Completed bags** at the top of the Sorting Room. Select the bag matching the label in front of you, then choose **Scan this bag**. The app checks that the scan matches the selected bag. Scanning a bag that is in transit receives it at the warehouse; choose **Sort an item** in its details to begin.

The selected bag and original donor stay visible above the item collection. The category counts and displayed items are scoped to that bag. Use **Sort next item** to continue without choosing the donor or bag again. **Change bag** switches lots; the close icon returns the collection to all bags. The item's original bag is locked during entry, and the backend prevents assigning a captured photo to another bag or item.

## Take pictures while sorting

Use **Take photos** in the item form. Allow camera access, frame the item and tap the shutter. Each shot saves automatically to PostgreSQL; keep the camera open for the next angle. Three shots complete clothing resale photography. Remove a thumbnail to retake it before saving the item.

The live camera requires HTTPS on tablets and iPads. **Device camera** requests the rear camera on supported mobile browsers. In the Android app, **Take photos** opens the native camera. To upload existing images on web or Android, use **Library**. Choose one JPEG, PNG or WebP at a time, wait for its thumbnail and **Saved to this bag**, then repeat. For clothing, capture the front, back and care label when visible. Photos attach to the original bag immediately and to the item on Save. Admins can open **People → Donors** to see a donor’s bags and item photos.

### Generate a product description with AI

The **Generate the item description with AI** chapter in the [User walkthrough](../artifacts/Thrift-for-Good-User-Walkthrough.mp4) shows the full process with a cotton-polyester T-shirt. The next chapter shows standard pricing, **Luxury item**, and the manual asking-price override.

1. In **Warehouse**, open a bag that’s being sorted and choose **Sort an item → Re-sale**. Add the product photos and check the thumbnails.
2. Confirm the photo check once the thumbnails show only the item and its labels. With local AI enabled, checking three saved photos starts analysis automatically. Use **Generate Item Description** to retry or analyze fewer photos. AI pre-fills readable colour, brand, clothing type and care-label material details. Clothing resale still needs three photos before saving.
3. Read the generated title and description. A readable blend appears with each fibre and percentage, for example **Material composition: 60% Cotton, 40% Polyester**. Check those figures against the care label. If retail lookup is enabled, select **Search for RRP** and check the exact model and retailer price before choosing **Use as verified RRP**. Select **Apply item details** to copy the draft and selected price to the form.
4. In **Resale pricing**, the suggested asking price is RRP divided by 7, rounded up to an AED 10 increment. Check **Luxury Item?** in the pricing section to divide by 5 instead. An RRP of AED 365 suggests AED 60, or AED 80 for a luxury item. You can edit the asking price before saving. [Retail lookup setup](CLIENT-ROLLOUT.md#enable-uae-retail-price-lookup)
5. Complete the required fields, save the item, and open it in **Inventory** to check the description, photos and retail reference.

If the AI button is missing, ask an admin to check the server’s [AI setup](CLIENT-ROLLOUT.md). Staff can still fill in the item details and save it manually.

### Change the online listing status

Open **Edit item** from the inventory record to revise the item name, location or asking price. Select **Save changes** and check the updated record. Use the listing control to update online status.

1. Open an **Available** resale item in **Inventory** and choose **Online listing → Change**.
2. In **Mark listed** or **Mark not listed**, confirm the stock location and select **Save**. Check the new status in the item details.
3. To change a Shopify listing, find the product by its full item reference in the SKU field and update it there. [Shopify admin guide](SHOPIFY.md)

### Record a sale

1. Open the available resale item from **Inventory** or scan its item QR. Confirm the reference and choose **Record sale**.
2. Enter the actual **Sale price (AED)** and select the **Sale location**. Choose a customer if appropriate or leave **Walk-in / anonymous customer** selected.
3. Select **Confirm sale**, then open **Inventory → Sold items** to verify the **Sold** status and activity history. The item leaves the **Active items** view and its online listing status in Thrift for Good resets to **Not listed**.

If your deployment uses Shopify POS for all sales, record the transaction in Shopify POS. The app hides **Record sale** in that configuration. [Shopify sales setup](CLIENT-ROLLOUT.md)

```mermaid
flowchart LR
  S[Sort item] --> R[Re-sale: available]
  S --> D[Donate: awaiting handover]
  S --> M[Mend or Clean: awaiting service]
  S --> X[Dispose: awaiting disposal]
  R --> SALE[Record sale and customer]
  D --> DONE[Confirm donated]
  X --> END[Confirm disposed]
  M --> OUT[Send to service]
  OUT --> BACK[Mark returned]
  BACK --> RE[Re-sort same item ID and QR]
  RE --> R
  RE --> D
  RE --> X
  RE --> M
```

Mending and cleaning do not create replacement items. The original QR stays attached during service and remains usable after re-sorting.

## Track an item back to its donation

1. Open the sold or unsold item in **Inventory** or scan its item QR.
2. Open **Original donation** to check the source bag and other items in it.
3. Review **Journey & activity** to see the item and bag actions recorded by staff.

## Printing and daily operation

- Print the bag label immediately after intake, or reprint it from the bag details.
- Print an item label after sorting. The current print template uses A4 sheets, dashed cut guides and approximately 36 mm QR codes. It is not aligned to a specific adhesive-sheet brand. Confirm printer scaling at 100%, scan a proof, and adjust the template before bulk printing.
- In Inventory, select item checkboxes or use **Select filtered labels**, then choose **View QR labels**. A preview accepts up to 100 labels.
- Keep the blank margin around QR codes and attach them to a flat tag or smooth area. Avoid folds and tape glare over the symbol.
- Use your server's stable reachable address before printing. Retain the same hostname if the server moves.
- If scanning fails, enter the printed reference in Scan QR. If a label is damaged, locate the item and reprint; do not create a duplicate record.
- Update storage location whenever an item moves. Do not mark a donation or disposal complete until the physical handover is done.
- Keep the bag's donor preference. No contact means no contact, even if an email address is present.

Each successful transition stores a timestamp and the signed-in staff name. Edits use version checks: a stale action is rejected so staff do not accidentally overwrite another worker's changes.
