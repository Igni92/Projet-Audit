#!/usr/bin/env python3
"""
SAP Business One Service Layer - Scraper d'audit complet
Base : GERVIFRAIS SARL
Objectif : récupérer le maximum de données financières, tarifaires, de charge,
           de stock et CRM pour audit et construction de graphiques.
Sortie : dossier sap_export/ rempli de CSV exploitables directement sous Excel/PowerBI.
"""

import requests
import json
import csv
import os
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# ──────────────────────────────────────────────────────────────────────────────
#  CONFIGURATION
# ──────────────────────────────────────────────────────────────────────────────
SAP_URL     = "https://185.57.12.2:40021/b1s/v1"
COMPANY_DB  = "GERVIFRAIS SARL"
USERNAME    = "GERJMG"
PASSWORD    = "Tks$Ws74"
OUTPUT_DIR  = Path("./sap_export")
PAGE_SIZE   = 20        # max autorisé par le SL par défaut
MAX_RETRIES = 4
RETRY_DELAY = 5         # secondes
TIMEOUT     = 60        # secondes par requête
# ──────────────────────────────────────────────────────────────────────────────

session = requests.Session()
session.verify = False
_login_time = None


# ══════════════════════════════════════════════════════════════════════════════
#  UTILITAIRES
# ══════════════════════════════════════════════════════════════════════════════

def log(msg, level="INFO"):
    ts = datetime.now().strftime("%H:%M:%S")
    print(f"[{ts}] [{level}] {msg}", flush=True)


def login():
    global _login_time
    log(f"Connexion à {SAP_URL} (base: {COMPANY_DB})...")
    for attempt in range(MAX_RETRIES):
        try:
            resp = session.post(
                f"{SAP_URL}/Login",
                json={"CompanyDB": COMPANY_DB, "UserName": USERNAME, "Password": PASSWORD},
                timeout=30,
            )
            if resp.status_code == 200:
                _login_time = time.time()
                log(f"Connexion réussie. SessionId: {resp.json().get('SessionId', '?')}")
                return True
            else:
                log(f"Login échoué (tentative {attempt+1}): {resp.status_code} - {resp.text[:300]}", "ERROR")
        except Exception as e:
            log(f"Erreur login (tentative {attempt+1}): {e}", "ERROR")
        time.sleep(RETRY_DELAY * (attempt + 1))
    log("Impossible de se connecter après plusieurs tentatives. Arrêt.", "ERROR")
    sys.exit(1)


def logout():
    try:
        session.post(f"{SAP_URL}/Logout", timeout=10)
        log("Déconnexion propre effectuée.")
    except Exception:
        pass


def _ensure_session():
    """Reconnecte si la session a plus de 25 minutes (expire à 30 min SAP)."""
    if _login_time and (time.time() - _login_time) > 1500:
        log("Session proche d'expiration, reconnexion préventive...", "WARN")
        login()


def get_raw(endpoint, params=None):
    _ensure_session()
    url = f"{SAP_URL}/{endpoint}"
    for attempt in range(MAX_RETRIES):
        try:
            resp = session.get(url, params=params, timeout=TIMEOUT)
            if resp.status_code == 200:
                return resp.json()
            elif resp.status_code == 401:
                log("Session expirée, reconnexion...", "WARN")
                login()
                continue
            elif resp.status_code == 404:
                log(f"Entité introuvable: {endpoint}", "WARN")
                return None
            else:
                log(f"GET {endpoint} -> {resp.status_code}: {resp.text[:250]}", "WARN")
                if attempt < MAX_RETRIES - 1:
                    time.sleep(RETRY_DELAY)
        except requests.exceptions.Timeout:
            log(f"Timeout GET {endpoint} (tentative {attempt+1})", "WARN")
            time.sleep(RETRY_DELAY * (attempt + 1))
        except Exception as e:
            log(f"Erreur GET {endpoint} (tentative {attempt+1}): {e}", "WARN")
            time.sleep(RETRY_DELAY)
    return None


def fetch_all(entity, select=None, filter_expr=None, order_by=None, expand=None):
    """Pagine automatiquement et retourne tous les enregistrements."""
    results = []
    skip = 0

    while True:
        params = {
            "$top": PAGE_SIZE,
            "$skip": skip,
            "$inlinecount": "allpages",
        }
        if select:
            params["$select"] = select
        if filter_expr:
            params["$filter"] = filter_expr
        if order_by:
            params["$orderby"] = order_by
        if expand:
            params["$expand"] = expand

        data = get_raw(entity, params)
        if not data:
            break

        page_data = data.get("value", [])
        if not page_data:
            break

        results.extend(page_data)
        total = data.get("odata.count", data.get("@odata.count", "?"))

        if skip == 0:
            log(f"  {entity}: total estimé = {total}")

        log(f"  {entity}: {len(results)}/{total} récupérés...")

        if len(page_data) < PAGE_SIZE:
            break
        skip += PAGE_SIZE

    log(f"  --> {entity}: {len(results)} enregistrements au total.")
    return results


def fetch_single(endpoint):
    """Récupère une ressource unique (non-collection)."""
    data = get_raw(endpoint)
    return data


def flatten(obj, prefix="", max_depth=4, _depth=0):
    """Aplatit récursivement un dict imbriqué pour export CSV."""
    items = {}
    if isinstance(obj, dict) and _depth < max_depth:
        for k, v in obj.items():
            key = f"{prefix}{k}" if prefix else k
            if isinstance(v, dict):
                items.update(flatten(v, f"{key}_", max_depth, _depth + 1))
            elif isinstance(v, list):
                # Les listes de dicts imbriqués sont sérialisées en JSON compact
                items[key] = json.dumps(v, ensure_ascii=False) if v else ""
            else:
                items[key] = v if v is not None else ""
    else:
        items[prefix.rstrip("_")] = json.dumps(obj, ensure_ascii=False) if isinstance(obj, (dict, list)) else (obj or "")
    return items


def to_csv(records, filename):
    if not records:
        log(f"  [vide] {filename} — rien à écrire.", "WARN")
        return 0
    path = OUTPUT_DIR / filename
    flat_rows = [flatten(r) for r in records]
    # Union de toutes les colonnes (ordre d'apparition)
    all_keys = list(dict.fromkeys(k for row in flat_rows for k in row))
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=all_keys, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(flat_rows)
    log(f"  Exporté: {filename} ({len(records)} lignes, {len(all_keys)} colonnes)")
    return len(records)


def safe_scrape(label, fn):
    log(f"\n{'─'*60}")
    log(f">>> {label}")
    try:
        fn()
    except Exception as e:
        log(f"ERREUR dans '{label}': {e}", "ERROR")
        traceback.print_exc()


# ══════════════════════════════════════════════════════════════════════════════
#  RÉFÉRENTIELS
# ══════════════════════════════════════════════════════════════════════════════

def scrape_company_info():
    data = fetch_single("CompanyInfo")
    if data:
        to_csv([data], "ref_company_info.csv")


def scrape_currencies():
    to_csv(fetch_all("Currencies"), "ref_currencies.csv")


def scrape_payment_terms():
    to_csv(fetch_all("PaymentTermsTypes"), "ref_payment_terms.csv")


def scrape_vat_groups():
    to_csv(fetch_all("VatGroups"), "ref_vat_groups.csv")


def scrape_financial_periods():
    to_csv(fetch_all("FinancialPeriods"), "ref_financial_periods.csv")


def scrape_account_segmentations():
    to_csv(fetch_all("AccountSegmentations"), "ref_account_segmentations.csv")


def scrape_dimensions():
    to_csv(fetch_all("Dimensions"), "ref_dimensions.csv")


def scrape_profit_centers():
    to_csv(fetch_all("ProfitCenters"), "ref_profit_centers.csv")


def scrape_distribution_rules():
    to_csv(fetch_all("DistributionRules"), "ref_distribution_rules.csv")


def scrape_projects():
    to_csv(fetch_all("Projects"), "ref_projects.csv")


def scrape_warehouses():
    to_csv(fetch_all("Warehouses"), "ref_warehouses.csv")


def scrape_bank_accounts():
    to_csv(fetch_all("BankAccounts"), "ref_bank_accounts.csv")


def scrape_house_bank_accounts():
    to_csv(fetch_all("HouseBankAccounts"), "ref_house_bank_accounts.csv")


def scrape_item_groups():
    to_csv(fetch_all("ItemGroups"), "ref_item_groups.csv")


def scrape_bp_groups():
    to_csv(fetch_all("BusinessPartnerGroups"), "ref_bp_groups.csv")


def scrape_sales_persons():
    to_csv(fetch_all("SalesPersons"), "ref_sales_persons.csv")


def scrape_shipping_types():
    to_csv(fetch_all("ShippingTypes"), "ref_shipping_types.csv")


def scrape_payment_methods():
    to_csv(fetch_all("PaymentMethods"), "ref_payment_methods.csv")


def scrape_countries():
    to_csv(fetch_all("Countries"), "ref_countries.csv")


def scrape_territories():
    to_csv(fetch_all("Territories"), "ref_territories.csv")


def scrape_industry_indicators():
    to_csv(fetch_all("IndustryIndicators"), "ref_industry_indicators.csv")


def scrape_units_of_measurement():
    to_csv(fetch_all("UnitsOfMeasurement"), "ref_units_of_measurement.csv")


def scrape_uom_groups():
    to_csv(fetch_all("UoMGroups"), "ref_uom_groups.csv")


def scrape_item_properties():
    to_csv(fetch_all("ItemProperties"), "ref_item_properties.csv")


def scrape_custom_fields():
    """Récupère les champs utilisateur (UDF) définis."""
    to_csv(fetch_all("UserFields"), "ref_user_defined_fields.csv")


def scrape_user_tables():
    to_csv(fetch_all("UserTables"), "ref_user_tables.csv")


def scrape_cockpits():
    to_csv(fetch_all("Cockpits"), "ref_cockpits.csv")


# ══════════════════════════════════════════════════════════════════════════════
#  TIERS & ARTICLES
# ══════════════════════════════════════════════════════════════════════════════

def scrape_business_partners():
    data = fetch_all("BusinessPartners")
    to_csv(data, "tiers_business_partners.csv")


def scrape_contacts():
    to_csv(fetch_all("ContactEmployees"), "tiers_contacts.csv")


def scrape_items():
    data = fetch_all("Items")
    to_csv(data, "articles_items.csv")


def scrape_item_prices():
    to_csv(fetch_all("PriceLists"), "tarif_price_lists.csv")
    to_csv(fetch_all("SpecialPrices"), "tarif_special_prices.csv")


def scrape_discount_groups():
    to_csv(fetch_all("DiscountGroups"), "tarif_discount_groups.csv")


def scrape_blanket_agreements():
    to_csv(fetch_all("BlanketAgreements"), "tarif_blanket_agreements.csv")


def scrape_employees():
    to_csv(fetch_all("EmployeesInfo"), "rh_employees.csv")


def scrape_departments():
    to_csv(fetch_all("Departments"), "rh_departments.csv")


def scrape_branches():
    to_csv(fetch_all("Branches"), "rh_branches.csv")


# ══════════════════════════════════════════════════════════════════════════════
#  ACHATS
# ══════════════════════════════════════════════════════════════════════════════

def scrape_purchase_quotations():
    to_csv(fetch_all("PurchaseQuotations", order_by="DocDate asc"), "achat_demandes_prix.csv")


def scrape_purchase_orders():
    to_csv(fetch_all("PurchaseOrders", order_by="DocDate asc"), "achat_commandes.csv")


def scrape_purchase_deliveries():
    to_csv(fetch_all("PurchaseDeliveryNotes", order_by="DocDate asc"), "achat_receptions.csv")


def scrape_invoices_ap():
    to_csv(fetch_all("PurchaseInvoices", order_by="DocDate asc"), "achat_factures.csv")


def scrape_credit_notes_ap():
    to_csv(fetch_all("PurchaseCreditNotes", order_by="DocDate asc"), "achat_avoirs.csv")


def scrape_purchase_returns():
    to_csv(fetch_all("PurchaseReturns", order_by="DocDate asc"), "achat_retours.csv")


def scrape_purchase_down_payments():
    to_csv(fetch_all("PurchaseDownPayments", order_by="DocDate asc"), "achat_acomptes.csv")


def scrape_goods_receipt():
    to_csv(fetch_all("GoodsReceiptPO", order_by="DocDate asc"), "achat_goods_receipt_po.csv")


# ══════════════════════════════════════════════════════════════════════════════
#  VENTES
# ══════════════════════════════════════════════════════════════════════════════

def scrape_quotations():
    to_csv(fetch_all("Quotations", order_by="DocDate asc"), "vente_devis.csv")


def scrape_sales_orders():
    to_csv(fetch_all("Orders", order_by="DocDate asc"), "vente_commandes.csv")


def scrape_deliveries():
    to_csv(fetch_all("DeliveryNotes", order_by="DocDate asc"), "vente_bons_livraison.csv")


def scrape_invoices_ar():
    to_csv(fetch_all("Invoices", order_by="DocDate asc"), "vente_factures.csv")


def scrape_credit_notes_ar():
    to_csv(fetch_all("CreditNotes", order_by="DocDate asc"), "vente_avoirs.csv")


def scrape_returns():
    to_csv(fetch_all("Returns", order_by="DocDate asc"), "vente_retours.csv")


def scrape_down_payments():
    to_csv(fetch_all("DownPayments", order_by="DocDate asc"), "vente_acomptes.csv")


# ══════════════════════════════════════════════════════════════════════════════
#  TRÉSORERIE & COMPTABILITÉ
# ══════════════════════════════════════════════════════════════════════════════

def scrape_incoming_payments():
    to_csv(fetch_all("IncomingPayments", order_by="DocDate asc"), "compta_paiements_entrants.csv")


def scrape_vendor_payments():
    to_csv(fetch_all("VendorPayments", order_by="DocDate asc"), "compta_paiements_sortants.csv")


def scrape_journal_entries():
    to_csv(fetch_all("JournalEntries", order_by="ReferenceDate asc"), "compta_ecritures.csv")


def scrape_chart_of_accounts():
    to_csv(fetch_all("ChartOfAccounts"), "compta_plan_comptable.csv")


def scrape_checks():
    to_csv(fetch_all("Checks"), "compta_cheques.csv")


def scrape_budgets():
    to_csv(fetch_all("Budgets"), "compta_budgets.csv")


def scrape_budget_scenarios():
    to_csv(fetch_all("BudgetScenarios"), "compta_budget_scenarios.csv")


def scrape_recurring_transactions():
    to_csv(fetch_all("RecurringTransactions"), "compta_transactions_recurrentes.csv")


def scrape_landed_costs():
    to_csv(fetch_all("LandedCosts", order_by="DocDate asc"), "compta_couts_debarquement.csv")


def scrape_withholding_tax():
    to_csv(fetch_all("WithholdingTaxCodes"), "compta_witholding_tax.csv")


def scrape_tax_invoice_report():
    to_csv(fetch_all("TaxInvoiceReport"), "compta_tax_invoice_report.csv")


def scrape_account_category():
    to_csv(fetch_all("AccountCategory"), "compta_account_categories.csv")


# ══════════════════════════════════════════════════════════════════════════════
#  STOCK & LOGISTIQUE
# ══════════════════════════════════════════════════════════════════════════════

def scrape_inventory_gen_entries():
    to_csv(fetch_all("InventoryGenEntries", order_by="DocDate asc"), "stock_entrees.csv")


def scrape_inventory_gen_exits():
    to_csv(fetch_all("InventoryGenExits", order_by="DocDate asc"), "stock_sorties.csv")


def scrape_stock_transfers():
    to_csv(fetch_all("StockTransfers", order_by="DocDate asc"), "stock_transferts.csv")


def scrape_inventory_countings():
    to_csv(fetch_all("InventoryCountings"), "stock_inventaires.csv")


def scrape_inventory_posting():
    to_csv(fetch_all("InventoryPostings"), "stock_postings.csv")


def scrape_batch_numbers():
    to_csv(fetch_all("BatchNumberDetails"), "stock_lots.csv")


def scrape_serial_numbers():
    to_csv(fetch_all("SerialNumberDetails"), "stock_series.csv")


def scrape_bin_locations():
    to_csv(fetch_all("BinLocations"), "stock_emplacements.csv")


def scrape_production_orders():
    to_csv(fetch_all("ProductionOrders", order_by="PostingDate asc"), "stock_ordres_fabrication.csv")


# ══════════════════════════════════════════════════════════════════════════════
#  CRM & SERVICE
# ══════════════════════════════════════════════════════════════════════════════

def scrape_activities():
    to_csv(fetch_all("Activities"), "crm_activites.csv")


def scrape_activity_types():
    to_csv(fetch_all("ActivityTypes"), "crm_types_activites.csv")


def scrape_service_contracts():
    to_csv(fetch_all("ServiceContracts"), "crm_contrats_service.csv")


def scrape_service_calls():
    to_csv(fetch_all("ServiceCalls"), "crm_appels_service.csv")


def scrape_queues():
    to_csv(fetch_all("Queues"), "crm_files_attente.csv")


def scrape_campaigns():
    to_csv(fetch_all("Campaigns"), "crm_campagnes.csv")


# ══════════════════════════════════════════════════════════════════════════════
#  RESSOURCES HUMAINES / PAIE
# ══════════════════════════════════════════════════════════════════════════════

def scrape_employee_absence():
    to_csv(fetch_all("EmployeeAbsenceInfo"), "rh_absences.csv")


def scrape_wage_types():
    to_csv(fetch_all("WageTypes"), "rh_types_salaires.csv")


def scrape_vacation():
    to_csv(fetch_all("VacationTakeOff"), "rh_conges.csv")


# ══════════════════════════════════════════════════════════════════════════════
#  DOCUMENTS DIVERS
# ══════════════════════════════════════════════════════════════════════════════

def scrape_drafts():
    to_csv(fetch_all("Drafts"), "divers_brouillons.csv")


def scrape_reminders():
    to_csv(fetch_all("Reminders"), "divers_relances.csv")


def scrape_dunning():
    to_csv(fetch_all("DunningTerms"), "divers_dunning_terms.csv")


def scrape_alerts():
    to_csv(fetch_all("AlertManagement"), "divers_alertes.csv")


def scrape_approval_requests():
    to_csv(fetch_all("ApprovalRequests"), "divers_demandes_approbation.csv")


def scrape_approval_templates():
    to_csv(fetch_all("ApprovalTemplates"), "divers_templates_approbation.csv")


def scrape_goods_issue():
    to_csv(fetch_all("GoodsIssue"), "divers_sorties_marchandises.csv")


def scrape_goods_return():
    to_csv(fetch_all("GoodsReturn"), "divers_retours_marchandises.csv")


def scrape_correction_invoice():
    to_csv(fetch_all("CorrectionInvoice"), "divers_factures_correctives.csv")


def scrape_correction_invoice_reversal():
    to_csv(fetch_all("CorrectionInvoiceReversal"), "divers_reversements.csv")


# ══════════════════════════════════════════════════════════════════════════════
#  RAPPORT SYNTHÈSE
# ══════════════════════════════════════════════════════════════════════════════

def generate_summary():
    summary = []
    for f in sorted(OUTPUT_DIR.glob("*.csv")):
        if f.name == "_summary.csv":
            continue
        try:
            with open(f, encoding="utf-8-sig") as fh:
                rows = max(0, sum(1 for _ in fh) - 1)
        except Exception:
            rows = -1
        size_kb = round(f.stat().st_size / 1024, 1)
        summary.append({
            "categorie": f.name.split("_")[0],
            "fichier": f.name,
            "lignes": rows,
            "taille_ko": size_kb,
        })
    to_csv(summary, "_summary.csv")

    print("\n" + "═" * 70)
    print(f"  EXPORT SAP TERMINÉ — {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"  Dossier : {OUTPUT_DIR.resolve()}")
    print("═" * 70)
    total_lines = 0
    for s in summary:
        flag = "  " if s["lignes"] > 0 else "⚠ "
        print(f"  {flag}{s['fichier']:<55} {s['lignes']:>7} lignes  {s['taille_ko']:>8} Ko")
        total_lines += max(0, s["lignes"])
    print("─" * 70)
    print(f"  TOTAL : {len(summary)} fichiers  |  {total_lines:,} lignes de données")
    print("═" * 70)


# ══════════════════════════════════════════════════════════════════════════════
#  PIPELINE PRINCIPAL
# ══════════════════════════════════════════════════════════════════════════════

SCRAPERS = [
    # ── Référentiels ──────────────────────────────────────────────────────────
    ("Infos société",                   scrape_company_info),
    ("Devises",                         scrape_currencies),
    ("Conditions de paiement",          scrape_payment_terms),
    ("Groupes TVA",                     scrape_vat_groups),
    ("Périodes comptables",             scrape_financial_periods),
    ("Segmentation comptable",          scrape_account_segmentations),
    ("Axes analytiques",                scrape_dimensions),
    ("Centres de profit",               scrape_profit_centers),
    ("Règles de distribution",          scrape_distribution_rules),
    ("Projets",                         scrape_projects),
    ("Entrepôts",                       scrape_warehouses),
    ("Comptes bancaires",               scrape_bank_accounts),
    ("Banques maison",                  scrape_house_bank_accounts),
    ("Groupes articles",                scrape_item_groups),
    ("Groupes tiers",                   scrape_bp_groups),
    ("Commerciaux",                     scrape_sales_persons),
    ("Modes de livraison",              scrape_shipping_types),
    ("Moyens de paiement",              scrape_payment_methods),
    ("Pays",                            scrape_countries),
    ("Territoires",                     scrape_territories),
    ("Indicateurs secteur",             scrape_industry_indicators),
    ("Unités de mesure",                scrape_units_of_measurement),
    ("Groupes UOM",                     scrape_uom_groups),
    ("Propriétés articles",             scrape_item_properties),
    ("Champs utilisateur (UDF)",        scrape_custom_fields),
    ("Tables utilisateur",              scrape_user_tables),
    # ── Tiers & Articles ──────────────────────────────────────────────────────
    ("Tiers (clients & fournisseurs)",  scrape_business_partners),
    ("Contacts tiers",                  scrape_contacts),
    ("Articles",                        scrape_items),
    ("Tarifs & listes de prix",         scrape_item_prices),
    ("Groupes de remises",              scrape_discount_groups),
    ("Contrats cadres (blanket)",       scrape_blanket_agreements),
    # ── RH ────────────────────────────────────────────────────────────────────
    ("Employés",                        scrape_employees),
    ("Départements",                    scrape_departments),
    ("Agences",                         scrape_branches),
    ("Absences",                        scrape_employee_absence),
    ("Types de salaires",               scrape_wage_types),
    ("Congés",                          scrape_vacation),
    # ── Achats ────────────────────────────────────────────────────────────────
    ("Demandes de prix fournisseurs",   scrape_purchase_quotations),
    ("Commandes fournisseurs",          scrape_purchase_orders),
    ("Réceptions marchandises",         scrape_purchase_deliveries),
    ("Bons de réception (PO)",          scrape_goods_receipt),
    ("Factures fournisseurs",           scrape_invoices_ap),
    ("Avoirs fournisseurs",             scrape_credit_notes_ap),
    ("Retours fournisseurs",            scrape_purchase_returns),
    ("Acomptes fournisseurs",           scrape_purchase_down_payments),
    # ── Ventes ────────────────────────────────────────────────────────────────
    ("Devis clients",                   scrape_quotations),
    ("Commandes clients",               scrape_sales_orders),
    ("Bons de livraison",               scrape_deliveries),
    ("Factures clients",                scrape_invoices_ar),
    ("Avoirs clients",                  scrape_credit_notes_ar),
    ("Retours clients",                 scrape_returns),
    ("Acomptes clients",                scrape_down_payments),
    # ── Trésorerie & Comptabilité ─────────────────────────────────────────────
    ("Paiements entrants",              scrape_incoming_payments),
    ("Paiements sortants (fourniss.)",  scrape_vendor_payments),
    ("Écritures comptables",            scrape_journal_entries),
    ("Plan comptable",                  scrape_chart_of_accounts),
    ("Chèques",                         scrape_checks),
    ("Budgets",                         scrape_budgets),
    ("Scénarios budgétaires",           scrape_budget_scenarios),
    ("Transactions récurrentes",        scrape_recurring_transactions),
    ("Coûts de débarquement",           scrape_landed_costs),
    ("Retenues à la source",            scrape_withholding_tax),
    ("Rapport taxes (TVA)",             scrape_tax_invoice_report),
    ("Catégories de compte",            scrape_account_category),
    # ── Stock & Logistique ────────────────────────────────────────────────────
    ("Entrées de stock",                scrape_inventory_gen_entries),
    ("Sorties de stock",                scrape_inventory_gen_exits),
    ("Transferts de stock",             scrape_stock_transfers),
    ("Inventaires physiques",           scrape_inventory_countings),
    ("Postings inventaire",             scrape_inventory_posting),
    ("Lots (batch)",                    scrape_batch_numbers),
    ("Numéros de série",                scrape_serial_numbers),
    ("Emplacements magasin",            scrape_bin_locations),
    ("Ordres de fabrication",           scrape_production_orders),
    # ── CRM & Service ─────────────────────────────────────────────────────────
    ("Activités CRM",                   scrape_activities),
    ("Types d'activités",               scrape_activity_types),
    ("Contrats de service",             scrape_service_contracts),
    ("Appels de service",               scrape_service_calls),
    ("Files d'attente service",         scrape_queues),
    ("Campagnes marketing",             scrape_campaigns),
    # ── Divers ────────────────────────────────────────────────────────────────
    ("Brouillons",                      scrape_drafts),
    ("Relances",                        scrape_reminders),
    ("Termes de recouvrement",          scrape_dunning),
    ("Alertes système",                 scrape_alerts),
    ("Demandes d'approbation",          scrape_approval_requests),
    ("Templates d'approbation",         scrape_approval_templates),
    ("Sorties marchandises libres",     scrape_goods_issue),
    ("Retours marchandises libres",     scrape_goods_return),
    ("Factures correctives",            scrape_correction_invoice),
    ("Reversements factures",           scrape_correction_invoice_reversal),
]


def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    start = datetime.now()
    print("═" * 70)
    print(f"  SAP B1 AUDIT SCRAPER — démarrage {start.strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"  Serveur  : {SAP_URL}")
    print(f"  Base     : {COMPANY_DB}")
    print(f"  Sortie   : {OUTPUT_DIR.resolve()}")
    print("═" * 70)

    login()

    errors = []
    for label, fn in SCRAPERS:
        try:
            safe_scrape(label, fn)
        except Exception as e:
            errors.append((label, str(e)))

    logout()

    if errors:
        print("\n[ERREURS RENCONTRÉES]")
        for lbl, err in errors:
            print(f"  - {lbl}: {err}")

    generate_summary()
    elapsed = (datetime.now() - start).seconds
    print(f"\n  Durée totale : {elapsed // 60}m {elapsed % 60}s")


if __name__ == "__main__":
    main()
