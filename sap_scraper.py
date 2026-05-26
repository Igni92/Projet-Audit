#!/usr/bin/env python3
"""
SAP Service Layer - Scraper d'audit complet
Récupère le maximum de données financières, tarifaires et de charge.
Exporte tout en CSV pour analyse et graphiques.
"""

import requests
import json
import csv
import os
import sys
import time
import math
from datetime import datetime
from pathlib import Path
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# ─── Configuration ────────────────────────────────────────────────────────────
SAP_URL    = "https://185.57.12.2:40021/b1s/v1"
COMPANY_DB = "GERVIFRAIS"
USERNAME   = "GERJMG"
PASSWORD   = "Tks$Ws74"
OUTPUT_DIR = Path("./sap_export")
PAGE_SIZE  = 20          # SAP B1 SL default max per call
MAX_RETRIES = 3
RETRY_DELAY = 5          # secondes entre les retries
# ──────────────────────────────────────────────────────────────────────────────

session = requests.Session()
session.verify = False
session_id = None


def log(msg, level="INFO"):
    ts = datetime.now().strftime("%H:%M:%S")
    print(f"[{ts}] [{level}] {msg}")


def login():
    global session_id
    log("Connexion au SAP Service Layer...")
    resp = session.post(
        f"{SAP_URL}/Login",
        json={"CompanyDB": COMPANY_DB, "UserName": USERNAME, "Password": PASSWORD},
        timeout=30,
    )
    if resp.status_code != 200:
        log(f"Echec login: {resp.status_code} - {resp.text}", "ERROR")
        sys.exit(1)
    data = resp.json()
    session_id = data.get("SessionId")
    log(f"Connecté. SessionId: {session_id}")
    return session_id


def logout():
    try:
        session.post(f"{SAP_URL}/Logout", timeout=10)
        log("Déconnecté proprement.")
    except Exception:
        pass


def get(endpoint, params=None):
    """GET avec retry automatique."""
    url = f"{SAP_URL}/{endpoint}"
    for attempt in range(MAX_RETRIES):
        try:
            resp = session.get(url, params=params, timeout=60)
            if resp.status_code == 200:
                return resp.json()
            elif resp.status_code == 401:
                log("Session expirée, reconnexion...", "WARN")
                login()
                continue
            else:
                log(f"GET {endpoint} -> {resp.status_code}: {resp.text[:200]}", "WARN")
                return None
        except Exception as e:
            log(f"Erreur GET {endpoint} (tentative {attempt+1}): {e}", "WARN")
            time.sleep(RETRY_DELAY)
    return None


def fetch_all(entity, select=None, filter_expr=None, order_by=None, extra_params=None):
    """Pagine automatiquement sur toutes les pages d'une entité SAP."""
    results = []
    skip = 0
    params = {"$top": PAGE_SIZE, "$skip": skip, "$inlinecount": "allpages"}
    if select:
        params["$select"] = select
    if filter_expr:
        params["$filter"] = filter_expr
    if order_by:
        params["$orderby"] = order_by
    if extra_params:
        params.update(extra_params)

    # Première page pour connaître le total
    data = get(entity, params)
    if not data:
        log(f"Aucune donnée pour {entity}", "WARN")
        return []

    total = data.get("odata.count", data.get("@odata.count", "?"))
    page_data = data.get("value", [])
    results.extend(page_data)
    log(f"  {entity}: {len(results)}/{total} enregistrements récupérés...")

    # Pages suivantes
    while len(page_data) == PAGE_SIZE:
        skip += PAGE_SIZE
        params["$skip"] = skip
        data = get(entity, params)
        if not data:
            break
        page_data = data.get("value", [])
        results.extend(page_data)
        log(f"  {entity}: {len(results)}/{total} enregistrements récupérés...")

    log(f"  --> {entity}: TOTAL {len(results)} enregistrements.")
    return results


def flatten(obj, prefix=""):
    """Aplatit un dict imbriqué pour export CSV."""
    items = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            full_key = f"{prefix}{k}" if prefix else k
            if isinstance(v, dict):
                items.update(flatten(v, f"{full_key}_"))
            elif isinstance(v, list):
                items[full_key] = json.dumps(v, ensure_ascii=False)
            else:
                items[full_key] = v
    return items


def to_csv(records, filename):
    """Exporte une liste de dicts en CSV."""
    if not records:
        log(f"  Aucune donnée à écrire pour {filename}", "WARN")
        return
    path = OUTPUT_DIR / filename
    flat = [flatten(r) for r in records]
    all_keys = []
    seen = set()
    for row in flat:
        for k in row.keys():
            if k not in seen:
                all_keys.append(k)
                seen.add(k)
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=all_keys, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(flat)
    log(f"  Exporté: {filename} ({len(records)} lignes)")


# ─── Entités à scraper ────────────────────────────────────────────────────────

def scrape_business_partners():
    log("=== Tiers (BusinessPartners) ===")
    data = fetch_all("BusinessPartners")
    to_csv(data, "business_partners.csv")


def scrape_items():
    log("=== Articles (Items) ===")
    data = fetch_all("Items")
    to_csv(data, "items.csv")


def scrape_item_prices():
    log("=== Tarifs articles (ItemPrices via PriceLists) ===")
    # PriceLists
    price_lists = fetch_all("PriceLists")
    to_csv(price_lists, "price_lists.csv")
    # SpecialPrices
    special = fetch_all("SpecialPrices")
    to_csv(special, "special_prices.csv")


def scrape_invoices_ar():
    log("=== Factures clients (Invoices) ===")
    data = fetch_all("Invoices", order_by="DocDate asc")
    to_csv(data, "invoices_ar.csv")


def scrape_invoices_ap():
    log("=== Factures fournisseurs (PurchaseInvoices) ===")
    data = fetch_all("PurchaseInvoices", order_by="DocDate asc")
    to_csv(data, "invoices_ap.csv")


def scrape_credit_notes_ar():
    log("=== Avoirs clients (CreditNotes) ===")
    data = fetch_all("CreditNotes", order_by="DocDate asc")
    to_csv(data, "credit_notes_ar.csv")


def scrape_credit_notes_ap():
    log("=== Avoirs fournisseurs (PurchaseCreditNotes) ===")
    data = fetch_all("PurchaseCreditNotes", order_by="DocDate asc")
    to_csv(data, "credit_notes_ap.csv")


def scrape_sales_orders():
    log("=== Commandes clients (Orders) ===")
    data = fetch_all("Orders", order_by="DocDate asc")
    to_csv(data, "sales_orders.csv")


def scrape_purchase_orders():
    log("=== Commandes fournisseurs (PurchaseOrders) ===")
    data = fetch_all("PurchaseOrders", order_by="DocDate asc")
    to_csv(data, "purchase_orders.csv")


def scrape_deliveries():
    log("=== Bons de livraison (DeliveryNotes) ===")
    data = fetch_all("DeliveryNotes", order_by="DocDate asc")
    to_csv(data, "delivery_notes.csv")


def scrape_purchase_deliveries():
    log("=== Réceptions marchandises (PurchaseDeliveryNotes) ===")
    data = fetch_all("PurchaseDeliveryNotes", order_by="DocDate asc")
    to_csv(data, "purchase_deliveries.csv")


def scrape_payments_incoming():
    log("=== Paiements entrants (IncomingPayments) ===")
    data = fetch_all("IncomingPayments", order_by="DocDate asc")
    to_csv(data, "payments_incoming.csv")


def scrape_payments_outgoing():
    log("=== Paiements sortants (VendorPayments) ===")
    data = fetch_all("VendorPayments", order_by="DocDate asc")
    to_csv(data, "payments_outgoing.csv")


def scrape_journal_entries():
    log("=== Ecritures comptables (JournalEntries) ===")
    data = fetch_all("JournalEntries", order_by="ReferenceDate asc")
    to_csv(data, "journal_entries.csv")


def scrape_gl_accounts():
    log("=== Plan comptable (ChartOfAccounts) ===")
    data = fetch_all("ChartOfAccounts")
    to_csv(data, "chart_of_accounts.csv")


def scrape_inventory_transactions():
    log("=== Mouvements de stock (InventoryGenEntries / Exits) ===")
    entries = fetch_all("InventoryGenEntries", order_by="DocDate asc")
    to_csv(entries, "inventory_gen_entries.csv")
    exits = fetch_all("InventoryGenExits", order_by="DocDate asc")
    to_csv(exits, "inventory_gen_exits.csv")
    transfers = fetch_all("StockTransfers", order_by="DocDate asc")
    to_csv(transfers, "stock_transfers.csv")


def scrape_warehouses():
    log("=== Entrepôts (Warehouses) ===")
    data = fetch_all("Warehouses")
    to_csv(data, "warehouses.csv")


def scrape_employees():
    log("=== Employés (EmployeesInfo) ===")
    data = fetch_all("EmployeesInfo")
    to_csv(data, "employees.csv")


def scrape_quotations():
    log("=== Devis clients (Quotations) ===")
    data = fetch_all("Quotations", order_by="DocDate asc")
    to_csv(data, "quotations.csv")


def scrape_purchase_quotations():
    log("=== Demandes de prix fournisseurs (PurchaseQuotations) ===")
    data = fetch_all("PurchaseQuotations", order_by="DocDate asc")
    to_csv(data, "purchase_quotations.csv")


def scrape_returns():
    log("=== Retours clients (Returns) ===")
    data = fetch_all("Returns", order_by="DocDate asc")
    to_csv(data, "returns.csv")


def scrape_purchase_returns():
    log("=== Retours fournisseurs (PurchaseReturns) ===")
    data = fetch_all("PurchaseReturns", order_by="DocDate asc")
    to_csv(data, "purchase_returns.csv")


def scrape_down_payments():
    log("=== Acomptes clients (DownPayments) ===")
    data = fetch_all("DownPayments", order_by="DocDate asc")
    to_csv(data, "down_payments.csv")


def scrape_purchase_down_payments():
    log("=== Acomptes fournisseurs (PurchaseDownPayments) ===")
    data = fetch_all("PurchaseDownPayments", order_by="DocDate asc")
    to_csv(data, "purchase_down_payments.csv")


def scrape_drafts():
    log("=== Brouillons (Drafts) ===")
    data = fetch_all("Drafts")
    to_csv(data, "drafts.csv")


def scrape_taxes():
    log("=== Taxes (TaxTypes, VatGroups) ===")
    data = fetch_all("VatGroups")
    to_csv(data, "vat_groups.csv")


def scrape_currencies():
    log("=== Devises (Currencies) ===")
    data = fetch_all("Currencies")
    to_csv(data, "currencies.csv")


def scrape_payment_terms():
    log("=== Conditions de paiement (PaymentTermsTypes) ===")
    data = fetch_all("PaymentTermsTypes")
    to_csv(data, "payment_terms.csv")


def scrape_item_groups():
    log("=== Groupes d'articles (ItemGroups) ===")
    data = fetch_all("ItemGroups")
    to_csv(data, "item_groups.csv")


def scrape_bp_groups():
    log("=== Groupes de tiers (BusinessPartnerGroups) ===")
    data = fetch_all("BusinessPartnerGroups")
    to_csv(data, "bp_groups.csv")


def scrape_sales_persons():
    log("=== Commerciaux (SalesPersons) ===")
    data = fetch_all("SalesPersons")
    to_csv(data, "sales_persons.csv")


def scrape_dimensions():
    log("=== Axes analytiques (Dimensions) ===")
    data = fetch_all("Dimensions")
    to_csv(data, "dimensions.csv")


def scrape_cost_centers():
    log("=== Centres de coûts (ProfitCenters) ===")
    data = fetch_all("ProfitCenters")
    to_csv(data, "profit_centers.csv")


def scrape_distribution_rules():
    log("=== Règles de distribution (DistributionRules) ===")
    data = fetch_all("DistributionRules")
    to_csv(data, "distribution_rules.csv")


def scrape_projects():
    log("=== Projets (Projects) ===")
    data = fetch_all("Projects")
    to_csv(data, "projects.csv")


def scrape_banks():
    log("=== Banques (BankAccounts, HouseBankAccounts) ===")
    banks = fetch_all("BankAccounts")
    to_csv(banks, "bank_accounts.csv")
    house = fetch_all("HouseBankAccounts")
    to_csv(house, "house_bank_accounts.csv")


def scrape_checks():
    log("=== Chèques (Checks) ===")
    data = fetch_all("Checks")
    to_csv(data, "checks.csv")


def scrape_budgets():
    log("=== Budgets (Budgets) ===")
    data = fetch_all("Budgets")
    to_csv(data, "budgets.csv")


def scrape_goods_issue():
    log("=== Sorties marchandises (GoodsIssue => InventoryGenExits déjà fait) ===")
    pass


def scrape_service_contracts():
    log("=== Contrats de service (ServiceContracts) ===")
    data = fetch_all("ServiceContracts")
    to_csv(data, "service_contracts.csv")


def scrape_activities():
    log("=== Activités CRM (Activities) ===")
    data = fetch_all("Activities")
    to_csv(data, "activities.csv")


def scrape_landed_costs():
    log("=== Coûts débarqués (LandedCosts) ===")
    data = fetch_all("LandedCosts")
    to_csv(data, "landed_costs.csv")


def scrape_recurring_transactions():
    log("=== Transactions récurrentes (RecurringTransactions) ===")
    data = fetch_all("RecurringTransactions")
    to_csv(data, "recurring_transactions.csv")


def scrape_inventory_counting():
    log("=== Inventaires physiques (InventoryCountings) ===")
    data = fetch_all("InventoryCountings")
    to_csv(data, "inventory_countings.csv")


def scrape_company_info():
    log("=== Infos société (CompanyInfo) ===")
    data = get("CompanyInfo")
    if data:
        to_csv([data], "company_info.csv")


def scrape_financial_periods():
    log("=== Périodes comptables (FinancialPeriods) ===")
    data = fetch_all("FinancialPeriods")
    to_csv(data, "financial_periods.csv")


def scrape_account_segmentation():
    log("=== Segmentation comptable (AccountSegmentations) ===")
    data = fetch_all("AccountSegmentations")
    to_csv(data, "account_segmentations.csv")


def generate_summary():
    """Génère un fichier résumé de l'export."""
    summary = []
    for f in sorted(OUTPUT_DIR.glob("*.csv")):
        with open(f, encoding="utf-8-sig") as fh:
            reader = csv.reader(fh)
            rows = sum(1 for _ in reader) - 1
        summary.append({"fichier": f.name, "lignes": rows, "taille_ko": round(f.stat().st_size / 1024, 1)})
    to_csv(summary, "_summary.csv")
    log(f"\n{'='*60}")
    log(f"EXPORT TERMINÉ - {len(summary)} fichiers CSV générés")
    log(f"Dossier: {OUTPUT_DIR.resolve()}")
    log(f"{'='*60}")
    for s in summary:
        log(f"  {s['fichier']:<50} {s['lignes']:>6} lignes  {s['taille_ko']:>8} Ko")


# ─── Pipeline principal ────────────────────────────────────────────────────────

def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    log(f"Démarrage scraping SAP - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    log(f"Serveur: {SAP_URL}")
    log(f"Base: {COMPANY_DB}")
    log(f"Dossier sortie: {OUTPUT_DIR.resolve()}")

    login()

    scrapers = [
        # Référentiels
        scrape_company_info,
        scrape_currencies,
        scrape_payment_terms,
        scrape_taxes,
        scrape_item_groups,
        scrape_bp_groups,
        scrape_sales_persons,
        scrape_financial_periods,
        scrape_account_segmentation,
        scrape_dimensions,
        scrape_cost_centers,
        scrape_distribution_rules,
        scrape_projects,
        scrape_warehouses,
        scrape_banks,
        # Tiers & Articles
        scrape_business_partners,
        scrape_items,
        scrape_item_prices,
        scrape_employees,
        # Achats
        scrape_purchase_quotations,
        scrape_purchase_orders,
        scrape_purchase_deliveries,
        scrape_invoices_ap,
        scrape_credit_notes_ap,
        scrape_purchase_down_payments,
        scrape_purchase_returns,
        # Ventes
        scrape_quotations,
        scrape_sales_orders,
        scrape_deliveries,
        scrape_invoices_ar,
        scrape_credit_notes_ar,
        scrape_down_payments,
        scrape_returns,
        # Trésorerie & Compta
        scrape_payments_incoming,
        scrape_payments_outgoing,
        scrape_checks,
        scrape_journal_entries,
        scrape_gl_accounts,
        scrape_budgets,
        scrape_recurring_transactions,
        scrape_landed_costs,
        # Stock
        scrape_inventory_transactions,
        scrape_inventory_counting,
        # CRM / Autre
        scrape_activities,
        scrape_service_contracts,
        scrape_drafts,
    ]

    errors = []
    for scraper in scrapers:
        try:
            scraper()
        except Exception as e:
            log(f"Erreur dans {scraper.__name__}: {e}", "ERROR")
            errors.append(scraper.__name__)

    logout()

    if errors:
        log(f"\nErreurs rencontrées sur: {', '.join(errors)}", "WARN")

    generate_summary()


if __name__ == "__main__":
    main()
