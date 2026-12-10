# Admin guide

Use this guide for the tools available to Admin accounts. For daily work in Donations, Warehouse and Inventory, follow the [User guide](WORKFLOW.md).

| Admin walkthrough chapter | Time |
| --- | --- |
| Overview and stock reporting | 0:16 |
| Donors, customers and linked activity | 0:39 |
| Manage supporting causes | 1:15 |
| Create an account and choose a role | 1:34 |
| Reset passwords and remove User accounts | 1:54 |
| Remove an incorrect inventory record | 2:14 |

[Watch the Admin walkthrough](../artifacts/Thrift-for-Good-Admin-Walkthrough.mp4)

## Open the Admin workspace

Sign in with an Admin account using the same sign-in screen as other staff. Select **Try new layout** in the header to match the walkthrough. On a phone or in the Android app, tap the layout icon. In the updated mobile layout, open **More** for **Overview**, **People**, **Causes**, **Accounts**, and **Process guide**.

The layout choice applies to your browser or Android app. Use **Back to original** to switch back. Both layouts use the same records and permissions. If the server has no Admin, follow the first-account setup in the [deployment guide](DEPLOYMENT.md).

## Review sales and stock in Overview

1. Open **Overview** to review sales and stock, then select **View sold items** to inspect the underlying inventory records.
2. Read the location breakdowns separately. Sales use the location recorded on each sale. Inventory by drop-off uses the original donation’s drop-off location.
3. Use the other overview panels to open Donations, Warehouse, People or Causes where you can review the individual records behind the totals.

## Manage donor and customer records

1. Open **People** and select **Donors** or **Customers**. Use **Search people** to find a name or email.
2. Select a donor’s name to see their original bags, linked items and photos. Under **Customers**, select a purchased item to see its record when it is still in inventory.
3. Use **Add donor**, **Add customer**, or **Edit** to maintain the directory. Leave **No contact** selected unless contact is agreed. Email or phone contact requires the matching contact detail.
4. Use **Remove** to take a record out of the active directory. Historical links to donations, items and sales are retained.

## Manage supporting causes

Open **Causes** and choose **Add a cause**. Enter a name and description, then save. Each cause shows linked item and sale counts. Use **Edit** to correct its details or **Remove** to retire it from active selection.

Where **Gulf for Good** is active, it is the default resale cause. Staff can choose another active cause when the sorting form shows **Supporting cause**. If your deployment has a fixed active cause, the app assigns it automatically. [Deployment configuration](CLIENT-ROLLOUT.md)

## Manage staff accounts

| Task | Steps |
| --- | --- |
| Create an account | On **Accounts**, select **Create account**. Enter the display name and username, choose **User** or **Admin**, and set a password of at least 12 characters. |
| Update an account | Select **Edit account** to update the display name or username. Role selection is available when creating the account. |
| Reset a password | Select **Reset password** and enter a new password of at least 12 characters. The affected account is signed out on all devices. Resetting your own password sends you back to sign-in. |
| Remove a User account | Select **Delete account**, check the displayed identity, and confirm. The app deletes the User account and ends its active sessions. |

Give a **User** account to staff who work in Donations, Warehouse and Inventory. Use an **Admin** account for people who need the management features in this guide.

## Remove an incorrect inventory record

1. In **Inventory**, open the item and check its name, full item reference and original donation.
2. Select **Delete item** and type `DELETE` to confirm.
3. The item leaves active inventory and its online listing status is cleared in Thrift for Good. Its existing sales and activity history are retained. If the item has an external listing, check the storefront separately. [Shopify admin guide](SHOPIFY.md)

## Support the staff workflow

- For the AI description and care-label blend workflow, see the [User guide](WORKFLOW.md#generate-a-product-description-with-ai).
- For enabling AI and optional UAE retail lookup, see the [rollout guide](CLIENT-ROLLOUT.md#enable-uae-retail-price-lookup).
- For server setup, maintenance and recovery, see the [deployment guide](DEPLOYMENT.md).
