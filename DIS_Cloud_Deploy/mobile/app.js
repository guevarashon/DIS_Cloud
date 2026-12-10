
const API_BASE = "https://dis-backend-0dyb.onrender.com";

const loginScreen = document.getElementById("loginScreen");
const dashboardScreen = document.getElementById("dashboardScreen");
const loginForm = document.getElementById("loginForm");
const message = document.getElementById("message");
const dashboardMessage = document.getElementById("dashboardMessage");

function getToken() {
    return sessionStorage.getItem("dis_token");
}

function clearSession() {
    sessionStorage.removeItem("dis_token");
    sessionStorage.removeItem("dis_username");
    sessionStorage.removeItem("dis_role");
    sessionStorage.removeItem("dis_permissions");
}

function showLogin(text = "") {
    clearSession();
    dashboardScreen.hidden = true;
    loginScreen.hidden = false;
    message.textContent = text;
    message.style.color = "#b91c1c";
    document.getElementById("password").value = "";
}

function showDashboard() {
    loginScreen.hidden = true;
    dashboardScreen.hidden = false;
}

function getPermissions(value) {
    if (Array.isArray(value)) {
        return value;
    }

    if (value && typeof value === "object") {
        return Object.keys(value).filter(key => value[key] === true);
    }

    return [];
}

function hasPermission(permission) {
    const role = (
        sessionStorage.getItem("dis_role") || ""
    ).toLowerCase();

    if (role === "administrator") {
        return true;
    }

    const permissions = getPermissions(
        JSON.parse(sessionStorage.getItem("dis_permissions") || "[]")
    );

    return permissions.includes(permission);
}

async function apiRequest(path, options = {}) {
    const headers = new Headers(options.headers || {});
    const token = getToken();

    if (token) {
        headers.set("Authorization", `Bearer ${token}`);
    }

    const response = await fetch(`${API_BASE}${path}`, {
        ...options,
        headers
    });

    if (response.status === 401) {
        showLogin("Your session has expired. Please sign in again.");
        throw new Error("Session expired.");
    }

    return response;
}

async function readResponse(response) {
    const data = await response.json();

    if (!response.ok) {
        throw new Error(data.detail || "Request failed.");
    }

    return data;
}

function createSummaryCard(label, value) {
    const card = document.createElement("div");
    card.className = "summary-card";

    const heading = document.createElement("p");
    heading.textContent = label;

    const number = document.createElement("strong");
    number.textContent = Number(value || 0).toLocaleString();

    card.append(heading, number);
    return card;
}

async function loadDashboardSummary() {
    const section = document.getElementById("summarySection");
    const grid = document.getElementById("summaryGrid");

    section.hidden = true;
    grid.replaceChildren();

    if (!hasPermission("inventory")) {
        return;
    }

    try {
        const response = await apiRequest("/dashboard/summary");
        const data = await readResponse(response);

        grid.append(
            createSummaryCard("Total Parts", data.total_parts),
            createSummaryCard("Open Orders", data.open_orders),
            createSummaryCard("Low Stock", data.low_stock),
            createSummaryCard("Received Today", data.received_today)
        );

        section.hidden = false;

    } catch (error) {
        if (error.message !== "Session expired.") {
            dashboardMessage.textContent =
                "Dashboard summary is temporarily unavailable.";
        }
    }
}


function addModule(container, name) {
    const clickable =
        name === "Inventory" ||
        name === "Purchase Orders" ||
        name === "Suppliers";

    const card = document.createElement(
        clickable ? "button" : "div"
    );

    card.className = "module-button";
    card.textContent = name;

    if (clickable) {
        card.type = "button";

        if (name === "Inventory") {
            card.addEventListener("click", openInventory);
        } else if (name === "Purchase Orders") {
            card.addEventListener("click", openPurchaseOrders);
        } else if (name === "Suppliers") {
            card.addEventListener("click", openSuppliers);
        }
    }

    container.appendChild(card);
}


let purchaseOrdersCache = [];

let poDraftItems = [];
let poInventoryCache = [];
let poSuppliersCache = [];
let poCustomersCache = [];

async function loadPoSuppliers() {
    const select = document.getElementById("poSupplier");
    select.replaceChildren();

    const placeholder = document.createElement("option");
    placeholder.value = "";
    placeholder.textContent = "Loading suppliers...";
    select.appendChild(placeholder);

    try {
        const response = await apiRequest("/suppliers");
        const data = await readResponse(response);

        poSuppliersCache = data.suppliers || [];
        select.replaceChildren();

        const first = document.createElement("option");
        first.value = "";
        first.textContent = "Select Supplier";
        select.appendChild(first);

        poSuppliersCache.forEach(supplier => {
            const option = document.createElement("option");
            option.value = supplier.supplier_name;
            option.textContent = supplier.supplier_name;
            select.appendChild(option);
        });

    } catch (error) {
        select.replaceChildren();

        const option = document.createElement("option");
        option.value = "";
        option.textContent = "Unable to load suppliers";
        select.appendChild(option);

        document.getElementById("poFormMessage").textContent =
            error.message;
    }
}

async function loadPoCustomers() {
    const select = document.getElementById("poCustomer");
    select.replaceChildren();

    const placeholder = document.createElement("option");
    placeholder.value = "";
    placeholder.textContent = "Loading customers...";
    select.appendChild(placeholder);

    try {
        const response = await apiRequest("/orders/customers");
        const data = await readResponse(response);

        poCustomersCache = data.customers || [];
        select.replaceChildren();

        const first = document.createElement("option");
        first.value = "";
        first.textContent = "Select Customer";
        select.appendChild(first);

        poCustomersCache.forEach(customer => {
            const option = document.createElement("option");
            option.value = customer.id;
            option.textContent =
                customer.customer_code + " - " +
                customer.customer_name;
            select.appendChild(option);
        });

    } catch (error) {
        select.replaceChildren();

        const option = document.createElement("option");
        option.value = "";
        option.textContent = "Unable to load customers";
        select.appendChild(option);

        document.getElementById("poFormMessage").textContent =
            error.message;
    }
}

async function searchPoInventory() {
    const search = document.getElementById("poPartSearch")
        .value.trim();

    const select = document.getElementById("poPart");
    select.replaceChildren();

    if (!search) {
        const option = document.createElement("option");
        option.value = "";
        option.textContent = "Search and select an item";
        select.appendChild(option);
        poInventoryCache = [];
        return;
    }

    try {
        const response = await apiRequest(
            "/inventory?search=" + encodeURIComponent(search)
        );

        const data = await readResponse(response);
        poInventoryCache = data.inventory || [];

        select.replaceChildren();

        const first = document.createElement("option");
        first.value = "";
        first.textContent = "Select Inventory Item";
        select.appendChild(first);

        poInventoryCache.forEach(part => {
            const option = document.createElement("option");
            option.value = part.id;
            option.textContent = part.code + " - " + part.name;
            select.appendChild(option);
        });

    } catch (error) {
        document.getElementById("poFormMessage").textContent =
            error.message;
    }
}

async function openCreatePurchaseOrderForm() {
    const form = document.getElementById("purchaseOrderForm");

    poDraftItems = [];
    renderPoDraftItems();

    document.getElementById("poNumber").value = "";
    document.getElementById("poSupplier").value = "";
    document.getElementById("poOrderType").value = "Replenishment";
    document.getElementById("poCustomer").value = "";
    document.getElementById("poCustomerContainer").hidden = true;
    document.getElementById("poOrderDate").value =
        new Date().toLocaleDateString("en-CA");
    document.getElementById("poExpectedDate").value = "";
    document.getElementById("poPartSearch").value = "";
    document.getElementById("poQuantity").value = "";
    document.getElementById("poUnitCost").value = "";
    document.getElementById("poFormMessage").textContent = "";

    document.getElementById("poPart").replaceChildren();

    const option = document.createElement("option");
    option.value = "";
    option.textContent = "Search and select an item";
    document.getElementById("poPart").appendChild(option);

    form.hidden = false;

    await Promise.all([
        loadPoSuppliers(),
        loadPoCustomers()
    ]);
}

async function savePurchaseOrderDraft() {
    const message = document.getElementById("poFormMessage");

    const po = document.getElementById("poNumber").value.trim();
    const supplier = document.getElementById("poSupplier").value;
    const orderType = document.getElementById("poOrderType").value;
    const customerValue = document.getElementById("poCustomer").value;
    const orderDate = document.getElementById("poOrderDate").value;
    const expectedDate = document.getElementById("poExpectedDate").value;

    if (!po) {
        message.textContent = "Enter the P.O. number.";
        return;
    }

    if (!supplier) {
        message.textContent = "Select a supplier.";
        return;
    }

    if (!poDraftItems.length) {
        message.textContent = "Add at least one item to the P.O.";
        return;
    }

    if (orderType === "Customer Order" && !customerValue) {
        message.textContent = "Select a customer for this Customer Order.";
        return;
    }

    const payloads = poDraftItems.map(item => ({
        po,
        part_id: item.part_id,
        supplier,
        qty_ordered: item.qty_ordered,
        unit_cost: item.unit_cost,
        order_date: orderDate || null,
        expected_date: expectedDate || null,
        order_type: orderType,
        customer_id: orderType === "Customer Order"
            ? Number(customerValue)
            : null
    }));

    const button = document.getElementById("savePurchaseOrderButton");
    button.disabled = true;
    message.textContent = "Saving P.O. draft...";

    let savedCount = 0;

    try {
        for (const payload of payloads) {
            const response = await apiRequest("/orders", {
                method: "POST",
                headers: {
                    "Content-Type": "application/json"
                },
                body: JSON.stringify(payload)
            });

            await readResponse(response);
            savedCount++;
        }

        message.textContent =
            "P.O. " + po + " saved successfully with " +
            savedCount + " item(s).";

        poDraftItems = [];
        renderPoDraftItems();

        document.getElementById("purchaseOrderForm").hidden = true;

        await loadPurchaseOrders();

    } catch (error) {
        message.textContent =
            "Save stopped after " + savedCount +
            " of " + payloads.length +
            " item(s). " + error.message +
            (savedCount
                ? " The P.O. may be partially saved. Do not retry until you check its details."
                : "");
    } finally {
        button.disabled = false;
    }
}


function addPoDraftItem() {
    const partId = Number(
        document.getElementById("poPart").value
    );

    const quantity = Number(
        document.getElementById("poQuantity").value
    );

    const unitCost = Number(
        document.getElementById("poUnitCost").value
    );

    const message = document.getElementById("poFormMessage");

    const part = poInventoryCache.find(
        item => Number(item.id) === partId
    );

    if (!part) {
        message.textContent = "Please search and select an inventory item.";
        return;
    }

    if (!Number.isInteger(quantity) || quantity <= 0) {
        message.textContent = "Enter a valid whole-number quantity.";
        return;
    }

    if (!Number.isFinite(unitCost) || unitCost < 0) {
        message.textContent = "Enter a valid unit cost.";
        return;
    }

    poDraftItems.push({
        part_id: partId,
        part_code: part.code,
        part_name: part.name,
        qty_ordered: quantity,
        unit_cost: unitCost
    });

    renderPoDraftItems();

    document.getElementById("poPartSearch").value = "";
    document.getElementById("poQuantity").value = "";
    document.getElementById("poUnitCost").value = "";

    const select = document.getElementById("poPart");
    select.replaceChildren();

    const option = document.createElement("option");
    option.value = "";
    option.textContent = "Search and select an item";
    select.appendChild(option);

    poInventoryCache = [];
    message.textContent = "Item added to P.O. draft.";
}

function renderPoDraftItems() {
    const container = document.getElementById("poItemList");
    container.replaceChildren();

    if (!poDraftItems.length) {
        const empty = document.createElement("p");
        empty.textContent = "No items added yet.";
        container.appendChild(empty);
        return;
    }

    poDraftItems.forEach((item, index) => {
        const row = document.createElement("div");
        row.className = "po-line";

        const name = document.createElement("p");
        name.textContent =
            item.part_code + " - " + item.part_name;

        const details = document.createElement("p");
        details.textContent =
            "Quantity: " + item.qty_ordered +
            " | Unit Cost: PHP " +
            Number(item.unit_cost).toFixed(2);

        const subtotal = document.createElement("p");
        subtotal.textContent =
            "Line Total: PHP " +
            (item.qty_ordered * item.unit_cost).toFixed(2);

        const remove = document.createElement("button");
        remove.type = "button";
        remove.textContent = "Remove Item";

        remove.addEventListener("click", () => {
            poDraftItems.splice(index, 1);
            renderPoDraftItems();
        });

        row.append(name, details, subtotal, remove);
        container.appendChild(row);
    });

    const total = poDraftItems.reduce(
        (sum, item) =>
            sum + item.qty_ordered * item.unit_cost,
        0
    );

    const totalRow = document.createElement("h3");
    totalRow.textContent =
        "P.O. Total: PHP " + total.toFixed(2);

    container.appendChild(totalRow);
}


async function openPurchaseOrders() {
    if (!hasPermission("orders")) {
        dashboardMessage.textContent =
            "You do not have permission to view purchase orders.";
        return;
    }

    document.getElementById("modulesSection").hidden = true;
    document.getElementById("summarySection").hidden = true;
    document.getElementById("purchaseOrdersWorkspace").hidden = false;

    document.getElementById("purchaseOrderSearch").value = "";

    await loadPurchaseOrders();
}

async function openSuppliers() {
    if (!hasPermission("suppliers")) {
        dashboardMessage.textContent =
            "You do not have permission to manage suppliers.";
        return;
    }

    document.getElementById("modulesSection").hidden = true;
    document.getElementById("summarySection").hidden = true;
    document.getElementById("suppliersWorkspace").hidden = false;

    document.getElementById("supplierSearch").value = "";

    await loadSuppliers();
}

function backToModulesSuppliers() {
    document.getElementById("suppliersWorkspace").hidden = true;
    document.getElementById("supplierForm").hidden = true;
    document.getElementById("modulesSection").hidden = false;

    if (hasPermission("inventory")) {
        document.getElementById("summarySection").hidden = false;
    }
}

let editingSupplierId = null;

function openSupplierForm(supplier = null) {
    editingSupplierId = supplier ? supplier.id : null;

    document.getElementById("supplierFormTitle").textContent =
        supplier ? "Edit Supplier" : "Add Supplier";

    document.getElementById("supplierCode").value =
        supplier ? supplier.supplier_code : "";

    document.getElementById("supplierName").value =
        supplier ? supplier.supplier_name : "";

    document.getElementById("supplierAddress").value =
        supplier ? supplier.address : "";

    document.getElementById("supplierPhone").value =
        supplier ? supplier.phone_number : "";

    document.getElementById("supplierFormMessage").textContent = "";

    document.getElementById("supplierForm").hidden = false;
}

function closeSupplierForm() {
    editingSupplierId = null;

    document.getElementById("supplierForm").hidden = true;
    document.getElementById("supplierFormMessage").textContent = "";
}

async function loadSuppliers() {
    const list = document.getElementById("supplierList");
    const status = document.getElementById("supplierMessage");
    const search = document.getElementById("supplierSearch").value.trim();

    list.replaceChildren();
    status.textContent = "Loading suppliers...";

    try {
        const response = await apiRequest(
            "/suppliers/manage?search=" + encodeURIComponent(search)
        );

        const data = await readResponse(response);
        const suppliers = data.suppliers || [];

        status.textContent = suppliers.length
            ? suppliers.length + " supplier(s) found."
            : "No suppliers found.";

        suppliers.forEach(supplier => {
            const card = document.createElement("div");
            card.className = "supplier-item";

            const heading = document.createElement("h3");
            heading.textContent = supplier.supplier_name;

            const code = document.createElement("p");
            code.textContent = "Supplier Code: " +
                supplier.supplier_code;

            const address = document.createElement("p");
            address.textContent = "Address: " +
                (supplier.address || "-");

            const phone = document.createElement("p");
            phone.textContent = "Phone: " +
                (supplier.phone_number || "-");

            const edit = document.createElement("button");
            edit.type = "button";
            edit.textContent = "Edit";
            edit.addEventListener("click", () => {
                openSupplierForm(supplier);
            });

            const remove = document.createElement("button");
            remove.type = "button";
            remove.textContent = "Delete";
            remove.addEventListener("click", async () => {
                if (!confirm(
                    "Delete supplier " +
                    supplier.supplier_name + "?"
                )) {
                    return;
                }

                try {
                    const deleteResponse = await apiRequest(
                        "/suppliers/" + supplier.id,
                        { method: "DELETE" }
                    );

                    await readResponse(deleteResponse);
                    status.textContent =
                        "Supplier deleted successfully.";

                    await loadSuppliers();

                } catch (error) {
                    alert(error.message);
                }
            });

            card.append(
                heading,
                code,
                address,
                phone,
                edit,
                remove
            );

            list.appendChild(card);
        });

    } catch (error) {
        status.textContent = error.message;
    }
}

async function saveSupplier() {
    const message = document.getElementById("supplierFormMessage");

    const code = document.getElementById("supplierCode")
        .value.trim();

    const name = document.getElementById("supplierName")
        .value.trim();

    const address = document.getElementById("supplierAddress")
        .value.trim();

    const phone = document.getElementById("supplierPhone")
        .value.trim();

    if (!code || !name) {
        message.textContent =
            "Supplier Code and Supplier Name are required.";
        return;
    }

    const payload = {
        code,
        name,
        address,
        phone
    };

    const button = document.getElementById("saveSupplierButton");
    button.disabled = true;
    message.textContent = "Saving supplier...";

    try {
        const isEditing = editingSupplierId !== null;

        const response = await apiRequest(
            isEditing
                ? "/suppliers/" + editingSupplierId
                : "/suppliers",
            {
                method: isEditing ? "PUT" : "POST",
                headers: {
                    "Content-Type": "application/json"
                },
                body: JSON.stringify(payload)
            }
        );

        await readResponse(response);

        closeSupplierForm();

        document.getElementById("supplierMessage").textContent =
            isEditing
                ? "Supplier updated successfully."
                : "Supplier added successfully.";

        await loadSuppliers();

    } catch (error) {
        message.textContent = error.message;
    } finally {
        button.disabled = false;
    }
}
async function loadPurchaseOrders() {
    const list = document.getElementById("purchaseOrderList");
    const status = document.getElementById("purchaseOrderMessage");

    list.replaceChildren();
    status.textContent = "Loading purchase orders...";

    try {
        const response = await apiRequest("/orders");
        const data = await readResponse(response);

        purchaseOrdersCache = data.orders || [];
        renderPurchaseOrders();

    } catch (error) {
        if (error.message !== "Session expired.") {
            status.textContent = error.message;
        }
    }
}


function renderPurchaseOrders() {
    const list = document.getElementById("purchaseOrderList");
    const status = document.getElementById("purchaseOrderMessage");
    const search = document.getElementById("purchaseOrderSearch")
        .value.trim().toLowerCase();

    list.replaceChildren();

    const filtered = purchaseOrdersCache.filter(po => {
        const searchable = [
            po.po,
            po.supplier,
            po.status
        ].join(" ").toLowerCase();

        return searchable.includes(search);
    });

    status.textContent = filtered.length
        ? filtered.length + " purchase order(s) found."
        : "No purchase orders found.";

    filtered.forEach(po => {
        const card = document.createElement("div");
        card.className = "po-item";

        const heading = document.createElement("h3");
        heading.textContent = "P.O. " + po.po;

        const supplier = document.createElement("p");
        supplier.textContent = "Supplier: " + (po.supplier || "-");

        const badge = document.createElement("span");
        badge.className = "po-status";
        badge.textContent = po.status || "Unknown";

        const quantities = document.createElement("p");
        quantities.textContent =
            "Items: " + po.item_lines +
            " | Ordered: " + po.qty_ordered +
            " | Received: " + po.qty_received +
            " | Remaining: " + po.qty_remaining;

        const dates = document.createElement("p");
        dates.textContent =
            "Order Date: " + (po.order_date || "-") +
            " | Expected: " + (po.expected_date || "-");

        const details = document.createElement("button");
        details.type = "button";
        details.textContent = "View Details";
        details.addEventListener("click", () => {
            loadPurchaseOrderDetails(po.po);
        });

        card.append(
            heading,
            supplier,
            badge,
            quantities,
            dates,
            details
        );

        list.appendChild(card);
    });
}


async function editPurchaseOrderItem(item, poData) {
    if (poData.sent) {
        alert("Sent P.O.s cannot be edited.");
        return;
    }

    if (Number(item.qty_received || 0) > 0) {
        alert("An item with received quantities cannot be edited here.");
        return;
    }

    const quantityInput = prompt(
        "Enter new quantity ordered:",
        item.qty_ordered
    );

    if (quantityInput === null) return;

    const quantity = Number(quantityInput);

    if (!Number.isInteger(quantity) || quantity <= 0) {
        alert("Enter a valid whole-number quantity.");
        return;
    }

    const costInput = prompt(
        "Enter new unit cost (PHP):",
        Number(item.unit_cost || 0).toFixed(2)
    );

    if (costInput === null) return;

    const unitCost = Number(costInput);

    if (!Number.isFinite(unitCost) || unitCost < 0) {
        alert("Enter a valid unit cost.");
        return;
    }

    const payload = {
        po: poData.po,
        part_id: item.part_id,
        supplier: poData.supplier,
        qty_ordered: quantity,
        unit_cost: unitCost,
        order_date: poData.order_date || null,
        expected_date: poData.expected_date || null,
        order_type: poData.order_type || "Replenishment",
        customer_id: poData.order_type === "Customer Order"
            ? Number(poData.customer_id)
            : null
    };

    try {
        const response = await apiRequest(
            "/orders/items/" + encodeURIComponent(item.order_id),
            {
                method: "PUT",
                headers: {
                    "Content-Type": "application/json"
                },
                body: JSON.stringify(payload)
            }
        );

        const result = await readResponse(response);

        alert(result.message || "P.O. item updated successfully.");

        await loadPurchaseOrderDetails(poData.po);
        await loadPurchaseOrders();

    } catch (error) {
        if (error.message !== "Session expired.") {
            alert(error.message);
        }
    }
}
async function loadPurchaseOrderDetails(poNumber) {
    const list = document.getElementById("purchaseOrderList");
    const status = document.getElementById("purchaseOrderMessage");

    list.replaceChildren();
    status.textContent = "Loading P.O. details...";

    try {
        const response = await apiRequest(
            "/orders/" + encodeURIComponent(poNumber)
        );

        const data = await readResponse(response);
        const items = data.item_lines || [];

        const hasReceivedItems = items.some(
            item => Number(item.qty_received || 0) > 0
        );

        const detail = document.createElement("div");
        detail.className = "po-detail";

        const heading = document.createElement("h3");
        heading.textContent = "Purchase Order " + data.po;
        detail.appendChild(heading);

        const fields = [
            ["Supplier", data.supplier],
            ["Supplier Code", data.supplier_code],
            ["Supplier Address", data.supplier_address],
            ["Supplier Phone", data.supplier_phone],
            ["Order Purpose", data.order_type || "Replenishment"],
            ["Customer", data.customer_name || "-"],
            ["Customer Code", data.customer_code || "-"],
            ["Order Date", data.order_date],
            ["Expected Date", data.expected_date],
            ["Confirmed", data.confirmed ? "Yes" : "No"],
            ["Sent to Receiving", data.sent ? "Yes" : "No"]
        ];

        fields.forEach(([label, value]) => {
            const row = document.createElement("p");
            row.textContent = label + ": " + (value ?? "-");
            detail.appendChild(row);
        });

        const itemsHeading = document.createElement("h3");
        itemsHeading.textContent = "Ordered Items";
        detail.appendChild(itemsHeading);

        items.forEach(item => {
            const line = document.createElement("div");
            line.className = "po-line";

            const name = document.createElement("p");
            name.textContent =
                (item.part_code || "-") + " - " +
                (item.part_name || "-");

            const quantities = document.createElement("p");
            quantities.textContent =
                "Ordered: " + item.qty_ordered +
                " | Received: " + item.qty_received +
                " | Remaining: " + item.qty_remaining;

            const cost = document.createElement("p");
            cost.textContent =
                "Unit Cost: PHP " +
                Number(item.unit_cost || 0).toFixed(2);

            const itemStatus = document.createElement("p");
            itemStatus.textContent =
                "Item Status: " + (item.status || "-");

            line.append(name, quantities, cost, itemStatus);
            if (
                !data.sent &&
                Number(item.qty_received || 0) === 0 &&
                hasPermission("orders")
            ) {
                const editButton = document.createElement("button");
                editButton.type = "button";
                editButton.textContent = "Edit Item";

                editButton.addEventListener("click", () => {
                    editPurchaseOrderItem(item, data);
                });

                line.appendChild(editButton);
            }

            if (
                !data.sent &&
                Number(item.qty_received || 0) === 0 &&
                hasPermission("orders")
            ) {
                const remove = document.createElement("button");
                remove.type = "button";
                remove.textContent = "Remove Item";

                remove.addEventListener("click", async () => {
                    if (!window.confirm(
                        "Remove " + item.part_code +
                        " from P.O. " + data.po + "?"
                    )) {
                        return;
                    }

                    remove.disabled = true;
                    remove.textContent = "Removing...";

                    try {
                        const result = await apiRequest(
                            "/orders/items/" +
                            encodeURIComponent(item.order_id),
                            { method: "DELETE" }
                        );

                        await readResponse(result);
                        await loadPurchaseOrderDetails(data.po);

                    } catch (error) {
                        if (error.message !== "Session expired.") {
                            alert(error.message);
                            remove.disabled = false;
                            remove.textContent = "Remove Item";
                        }
                    }
                });

                line.appendChild(remove);
            }

            detail.appendChild(line);
        });

        const total = items.reduce(
            (sum, item) =>
                sum +
                Number(item.qty_ordered || 0) *
                Number(item.unit_cost || 0),
            0
        );

        const totalRow = document.createElement("h3");
        totalRow.textContent = "P.O. Total: PHP " + total.toFixed(2);
        detail.appendChild(totalRow);

        if (!data.confirmed && !data.sent && items.length) {
            const confirmButton = document.createElement("button");
            confirmButton.type = "button";
            confirmButton.textContent = "Confirm P.O.";

            confirmButton.addEventListener("click", async () => {
                if (!window.confirm(
                    "Confirm P.O. " + data.po +
                    "? This does not send it to Receiving."
                )) {
                    return;
                }

                confirmButton.disabled = true;
                confirmButton.textContent = "Confirming...";

                try {
                    const result = await apiRequest(
                        "/orders/" + encodeURIComponent(data.po) +
                        "/confirm",
                        { method: "POST" }
                    );

                    await readResponse(result);
                    await loadPurchaseOrderDetails(data.po);
                    await loadPurchaseOrders();

                } catch (error) {
                    alert(error.message);
                    confirmButton.disabled = false;
                    confirmButton.textContent = "Confirm P.O.";
                }
            });

            detail.appendChild(confirmButton);
        }

        if (data.confirmed && !data.sent) {
            const sendButton = document.createElement("button");
            sendButton.type = "button";
            sendButton.textContent = "Send to Receiving";

            sendButton.addEventListener("click", async () => {
                if (!window.confirm(
                    "Send P.O. " + data.po +
                    " to Receiving? Editing will be locked."
                )) {
                    return;
                }

                sendButton.disabled = true;
                sendButton.textContent = "Sending...";

                try {
                    const result = await apiRequest(
                        "/orders/" + encodeURIComponent(data.po) +
                        "/send",
                        { method: "POST" }
                    );

                    await readResponse(result);
                    await loadPurchaseOrderDetails(data.po);
                    await loadPurchaseOrders();

                } catch (error) {
                    alert(error.message);
                    sendButton.disabled = false;
                    sendButton.textContent = "Send to Receiving";
                }
            });

            detail.appendChild(sendButton);
        }

        if (
            data.sent &&
            hasPermission("unsend_purchase_orders") &&
            !hasReceivedItems
        ) {
            const unsendButton = document.createElement("button");
            unsendButton.type = "button";
            unsendButton.textContent = "Unsend P.O.";

            unsendButton.addEventListener("click", async () => {
                if (!window.confirm(
                    "Unsend P.O. " + data.po +
                    "? It will be returned to an editable state."
                )) {
                    return;
                }

                unsendButton.disabled = true;
                unsendButton.textContent = "Unsending...";

                try {
                    const result = await apiRequest(
                        "/orders/" + encodeURIComponent(data.po) +
                        "/unsend",
                        { method: "POST" }
                    );

                    await readResponse(result);
                    await loadPurchaseOrderDetails(data.po);
                    await loadPurchaseOrders();

                } catch (error) {
                    alert(error.message);
                    unsendButton.disabled = false;
                    unsendButton.textContent = "Unsend P.O.";
                }
            });

            detail.appendChild(unsendButton);
        }

        if (
            !data.confirmed &&
            !data.sent &&
            !hasReceivedItems &&
            hasPermission("unsend_purchase_orders")
        ) {
            const deleteButton = document.createElement("button");
            deleteButton.type = "button";
            deleteButton.textContent = "Delete Entire P.O.";

            deleteButton.addEventListener("click", async () => {
                if (!window.confirm(
                    "Permanently delete draft P.O. " +
                    data.po + " and all its item lines?"
                )) {
                    return;
                }

                deleteButton.disabled = true;
                deleteButton.textContent = "Deleting...";

                try {
                    const result = await apiRequest(
                        "/orders/" + encodeURIComponent(data.po),
                        { method: "DELETE" }
                    );

                    await readResponse(result);
                    await loadPurchaseOrders();

                } catch (error) {
                    alert(error.message);
                    deleteButton.disabled = false;
                    deleteButton.textContent = "Delete Entire P.O.";
                }
            });

            detail.appendChild(deleteButton);
        }

        const back = document.createElement("button");
        back.type = "button";
        back.textContent = "Back to Purchase Orders";
        back.addEventListener("click", renderPurchaseOrders);

        detail.appendChild(back);
        list.appendChild(detail);

        status.textContent = "";

    } catch (error) {
        if (error.message !== "Session expired.") {
            status.textContent = error.message;
        }
    }
}


let editingInventoryId = null;

function updateInventoryPricingFields() {
    const markupMode = document.getElementById("itemMarkupMode").value;
    const pricingMode = document.getElementById("itemPricingMode").value;

    document.getElementById("itemMarkupGroup").hidden =
        markupMode !== "individual";

    document.getElementById("itemSellingPriceGroup").hidden =
        pricingMode !== "manual";

    document.getElementById("itemMarkupPercent").required =
        markupMode === "individual";

    document.getElementById("itemSellingPrice").required =
        pricingMode === "manual";
}

function openInventoryForm(part = null) {
    const form = document.getElementById("inventoryForm");

    editingInventoryId = part ? part.id : null;

    document.getElementById("inventoryFormTitle").textContent =
        part ? "Edit Inventory Item" : "Add New Item";

    document.getElementById("itemCode").value = part?.code || "";
    document.getElementById("itemName").value = part?.name || "";
    document.getElementById("itemCategory").value = part?.category || "";
    document.getElementById("itemUnit").value = part?.unit || "";
    document.getElementById("itemStock").value = part?.stock ?? 0;
    document.getElementById("itemReorderLevel").value =
        part?.reorder_level ?? 0;

    document.getElementById("itemMarkupMode").value =
        part?.markup_mode || "global";

    document.getElementById("itemMarkupPercent").value =
        part?.markup_percent ?? "";

    document.getElementById("itemPricingMode").value =
        part?.pricing_mode || "markup";

    document.getElementById("itemSellingPrice").value =
        part?.selling_price ?? 0;

    document.getElementById("saveInventoryButton").textContent =
        part ? "Update Item" : "Save Item";

    updateInventoryPricingFields();

    form.hidden = false;
    document.getElementById("inventoryList").hidden = true;

    form.scrollIntoView({ behavior: "smooth", block: "start" });
}

function closeInventoryForm() {
    document.getElementById("inventoryForm").hidden = true;
    document.getElementById("inventoryList").hidden = false;
    document.getElementById("inventoryItemForm").reset();

    editingInventoryId = null;
    updateInventoryPricingFields();
}

async function saveInventoryItem(event) {
    event.preventDefault();

    const isEditing = editingInventoryId !== null;

    if (isEditing && !hasPermission("edit_inventory")) {
        alert("You do not have permission to edit inventory.");
        return;
    }

    if (!isEditing && !hasPermission("inventory")) {
        alert("You do not have permission to add inventory.");
        return;
    }

    const markupMode = document.getElementById("itemMarkupMode").value;
    const pricingMode = document.getElementById("itemPricingMode").value;

    const payload = {
        code: document.getElementById("itemCode").value.trim(),
        name: document.getElementById("itemName").value.trim(),
        category: document.getElementById("itemCategory").value.trim(),
        unit: document.getElementById("itemUnit").value.trim(),
        stock: Number(document.getElementById("itemStock").value),
        reorder_level: Number(
            document.getElementById("itemReorderLevel").value
        ),
        markup_mode: markupMode,
        markup_percent: markupMode === "individual"
            ? Number(document.getElementById("itemMarkupPercent").value)
            : null,
        pricing_mode: pricingMode,
        selling_price: pricingMode === "manual"
            ? Number(document.getElementById("itemSellingPrice").value)
            : 0
    };

    if (
        !payload.code ||
        !payload.name ||
        !payload.unit ||
        !Number.isInteger(payload.stock) ||
        payload.stock < 0 ||
        !Number.isInteger(payload.reorder_level) ||
        payload.reorder_level < 0
    ) {
        alert("Please check the required fields and stock quantities.");
        return;
    }

    if (
        markupMode === "individual" &&
        (!Number.isFinite(payload.markup_percent) ||
            payload.markup_percent < 0)
    ) {
        alert("Please enter a valid markup percentage.");
        return;
    }

    if (
        pricingMode === "manual" &&
        (!Number.isFinite(payload.selling_price) ||
            payload.selling_price < 0)
    ) {
        alert("Please enter a valid selling price.");
        return;
    }

    const button = document.getElementById("saveInventoryButton");
    const status = document.getElementById("inventoryMessage");

    button.disabled = true;
    button.textContent = "Saving...";

    try {
        const url = isEditing
            ? "/inventory/" + encodeURIComponent(editingInventoryId)
            : "/inventory";

        const response = await apiRequest(url, {
            method: isEditing ? "PUT" : "POST",
            headers: {
                "Content-Type": "application/json"
            },
            body: JSON.stringify(payload)
        });

        const data = await readResponse(response);

        closeInventoryForm();
        status.textContent = data.message || "Inventory item saved.";

        await loadInventory();

    } catch (error) {
        if (error.message !== "Session expired.") {
            status.textContent = error.message;
            alert(error.message);
        }
    } finally {
        button.disabled = false;
        button.textContent = editingInventoryId !== null
            ? "Update Item"
            : "Save Item";
    }
}
async function openInventory() {
    if (!hasPermission("inventory")) {
        dashboardMessage.textContent =
            "You do not have permission to view inventory.";
        return;
    }

    document.getElementById("modulesSection").hidden = true;
    document.getElementById("summarySection").hidden = true;
    document.getElementById("inventoryWorkspace").hidden = false;

    document.getElementById("inventorySearch").value = "";

    await loadInventory();
}

function backToModules() {
    document.getElementById("inventoryWorkspace").hidden = true;
    document.getElementById("modulesSection").hidden = false;

    if (hasPermission("inventory")) {
        document.getElementById("summarySection").hidden = false;
    }
}

async function loadInventory() {
    const list = document.getElementById("inventoryList");
    const status = document.getElementById("inventoryMessage");
    const search = document.getElementById("inventorySearch").value.trim();

    list.replaceChildren();
    status.textContent = "Loading inventory...";

    try {
        const response = await apiRequest(
            "/inventory?search=" + encodeURIComponent(search)
        );

        const data = await readResponse(response);

        status.textContent = data.inventory.length
            ? data.inventory.length + " item(s) found."
            : "No inventory items found.";

        data.inventory.forEach(part => {
            const card = document.createElement("div");
            card.className = "inventory-item";

            const heading = document.createElement("h3");
            heading.textContent = part.name;

            const code = document.createElement("p");
            code.textContent = "Part Code: " + part.code;

            const category = document.createElement("p");
            category.textContent = "Category: " + (part.category || "-");

            const stock = document.createElement("p");
            stock.textContent =
                "Stock: " + part.stock + " " + (part.unit || "");

            const price = document.createElement("p");
            price.textContent =
                "Selling Price: " +
                Number(part.selling_price || 0).toFixed(2);

            const details = document.createElement("button");
            details.type = "button";
            details.textContent = "View Details";
            details.addEventListener("click", () => {
                loadInventoryDetails(part.id);
            });

            card.append(
                heading, code, category, stock, price, details
            );

            list.appendChild(card);
        });

    } catch (error) {
        if (error.message !== "Session expired.") {
            status.textContent = error.message;
        }
    }
}

async function loadInventoryDetails(partId) {
    const list = document.getElementById("inventoryList");
    const status = document.getElementById("inventoryMessage");

    status.textContent = "Loading part details...";
    list.replaceChildren();

    try {
        const response = await apiRequest(
            "/inventory/" + encodeURIComponent(partId)
        );

        const data = await readResponse(response);
        const part = data.part;

        const detail = document.createElement("div");
        detail.className = "inventory-detail";

        const heading = document.createElement("h3");
        heading.textContent = part.name;

        detail.appendChild(heading);

        const fields = [
            ["Part Code", part.code],
            ["Category", part.category],
            ["Unit", part.unit],
            ["Available Stock", part.stock],
            ["Reorder Level", part.reorder_level],
            ["Selling Price", Number(part.selling_price || 0).toFixed(2)]
        ];

        fields.forEach(([label, value]) => {
            const row = document.createElement("p");
            row.textContent = label + ": " + (value ?? "-");
            detail.appendChild(row);
        });
        if (hasPermission("edit_inventory")) {
            const edit = document.createElement("button");
            edit.type = "button";
            edit.textContent = "Edit Item";
            edit.addEventListener("click", () => {
                openInventoryForm(part);
            });

            detail.appendChild(edit);
        if (hasPermission("delete_inventory")) {
            const deleteButton = document.createElement("button");
            deleteButton.type = "button";
            deleteButton.textContent = "Delete Item";

            deleteButton.addEventListener("click", async () => {
                const confirmed = confirm(
                    "Are you sure you want to delete this item? " +
                    "It will be removed from active inventory, but its " +
                    "historical records will be preserved."
                );

                if (!confirmed) {
                    return;
                }

                deleteButton.disabled = true;
                deleteButton.textContent = "Deleting...";

                try {
                    const response = await apiRequest(
                        "/inventory/" + encodeURIComponent(part.id),
                        { method: "DELETE" }
                    );

                    const result = await readResponse(response);

                    status.textContent =
                        result.message || "Inventory item deleted.";

                    await loadInventory();

                } catch (error) {
                    if (error.message !== "Session expired.") {
                        status.textContent = error.message;
                        alert(error.message);
                    }

                    deleteButton.disabled = false;
                    deleteButton.textContent = "Delete Item";
                }
            });

            detail.appendChild(deleteButton);
        }
        }const back = document.createElement("button");
        back.type = "button";
        back.textContent = "Back to Inventory";
        back.addEventListener("click", loadInventory);

        detail.appendChild(back);
        list.appendChild(detail);

        status.textContent = "";

    } catch (error) {
        if (error.message !== "Session expired.") {
            status.textContent = error.message;
        }
    }
}

document.getElementById("addInventoryButton").addEventListener(
    "click",
    function () {
        if (!hasPermission("inventory")) {
            alert("You do not have permission to add inventory.");
            return;
        }

        openInventoryForm();
    }
);

document.getElementById("inventoryItemForm").addEventListener(
    "submit",
    saveInventoryItem
);

document.getElementById("cancelInventoryButton").addEventListener(
    "click",
    closeInventoryForm
);

document.getElementById("itemMarkupMode").addEventListener(
    "change",
    updateInventoryPricingFields
);

document.getElementById("itemPricingMode").addEventListener(
    "change",
    updateInventoryPricingFields
);
let inventorySearchTimeout;

document.getElementById("inventorySearch").addEventListener(
    "input",
    function () {
        clearTimeout(inventorySearchTimeout);

        inventorySearchTimeout = setTimeout(loadInventory, 350);
    }
);

document.getElementById("backToModules").addEventListener(
    "click",
    backToModules
);

document.getElementById("purchaseOrderSearch").addEventListener(
    "input",
    renderPurchaseOrders
);

document.getElementById("backToModulesSuppliers").addEventListener(
    "click",
    backToModulesSuppliers
);

document.getElementById("addSupplierButton").addEventListener(
    "click",
    () => openSupplierForm()
);

document.getElementById("saveSupplierButton").addEventListener(
    "click",
    saveSupplier
);

document.getElementById("cancelSupplierButton").addEventListener(
    "click",
    closeSupplierForm
);

document.getElementById("supplierSearch").addEventListener(
    "input",
    loadSuppliers
);

function buildModules() {
    const grid = document.getElementById("moduleGrid");
    grid.replaceChildren();

    const role = sessionStorage.getItem("dis_role") || "";

    if (hasPermission("inventory")) {
        addModule(grid, "Inventory");
    }

    if (hasPermission("orders")) {
        addModule(grid, "Purchase Orders");
    }

    if (hasPermission("suppliers")) {
        addModule(grid, "Suppliers");
    }

    if (hasPermission("receiving")) {
        addModule(grid, "Receiving");
    }

    if (hasPermission("sales")) {
        addModule(grid, "Sales");
    }

    if (hasPermission("customer_orders")) {
        addModule(grid, "Customer Orders");
    }

    if (
        hasPermission("customers") ||
        hasPermission("add_customers") ||
        hasPermission("edit_customers") ||
        hasPermission("delete_customers")
    ) {
        addModule(grid, "Customers");
    }

    if (hasPermission("inventory")) {
        addModule(grid, "Reports");
    }

    if (hasPermission("settings")) {
        addModule(grid, "Settings");
    }

    if (role.toLowerCase() === "administrator") {
        addModule(grid, "User Accounts & Permissions");
    }

    if (!grid.children.length) {
        const empty = document.createElement("p");
        empty.textContent = "No modules are assigned to this account.";
        grid.appendChild(empty);
    }
}

async function displayDashboard(account) {
    sessionStorage.setItem("dis_username", account.username || "");
    sessionStorage.setItem("dis_role", account.role || "");
    sessionStorage.setItem(
        "dis_permissions",
        JSON.stringify(account.permissions || [])
    );

    document.getElementById("employeeName").textContent =
        account.username || "Employee";

    document.getElementById("employeeRole").textContent =
        account.role || "User";

    dashboardMessage.textContent = "";

    buildModules();
    showDashboard();

    await loadDashboardSummary();
}

async function verifySession() {
    if (!getToken()) {
        showLogin();
        return;
    }

    try {
        const response = await apiRequest("/auth/me");
        const account = await readResponse(response);

        await displayDashboard(account);

    } catch (error) {
        if (error.message !== "Session expired.") {
            showLogin("Please sign in again.");
        }
    }
}

loginForm.addEventListener("submit", async function (event) {
    event.preventDefault();

    const username = document.getElementById("username").value.trim();
    const password = document.getElementById("password").value;

    message.textContent = "Signing in...";
    message.style.color = "#64748b";

    try {
        const response = await fetch(`${API_BASE}/auth/login`, {
            method: "POST",
            headers: {
                "Content-Type": "application/json"
            },
            body: JSON.stringify({ username, password })
        });

        const data = await readResponse(response);

        sessionStorage.setItem("dis_token", data.access_token);

        const accountResponse = await apiRequest("/auth/me");
        const account = await readResponse(accountResponse);

        document.getElementById("password").value = "";

        await displayDashboard(account);

    } catch (error) {
        if (error.message !== "Session expired.") {
            message.style.color = "#b91c1c";
            message.textContent = error.message;
        }
    }
});

document.getElementById("logoutButton").addEventListener("click", function () {
    showLogin("You have been logged out.");
    document.getElementById("username").value = "";
});

verifySession();

if ("serviceWorker" in navigator) {
    window.addEventListener("load", function () {
        navigator.serviceWorker.register("/mobile/sw.js")
            .catch(error => console.error("Service worker error:", error));
    });
}

document.getElementById("createPurchaseOrderButton").addEventListener(
    "click",
    openCreatePurchaseOrderForm
);

document.getElementById("addPoItemButton").addEventListener(
    "click",
    addPoDraftItem
);

document.getElementById("savePurchaseOrderButton").addEventListener(
    "click",
    savePurchaseOrderDraft
);

document.getElementById("cancelPurchaseOrderButton").addEventListener(
    "click",
    () => {
        document.getElementById("purchaseOrderForm").hidden = true;
        poDraftItems = [];
        renderPoDraftItems();
        document.getElementById("poFormMessage").textContent = "";
    }
);

document.getElementById("poPartSearch").addEventListener(
    "input",
    searchPoInventory
);

document.getElementById("poOrderType").addEventListener(
    "change",
    event => {
        const isCustomerOrder =
            event.target.value === "Customer Order";

        document.getElementById("poCustomerContainer").hidden =
            !isCustomerOrder;

        if (!isCustomerOrder) {
            document.getElementById("poCustomer").value = "";
        }
    }
);
