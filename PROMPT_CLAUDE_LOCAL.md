# Prompt pour Claude Code — Session locale avec accès SAP

Copie-colle ce texte dans une nouvelle session Claude Code lancée depuis ta machine locale.

---

## CONTEXTE

Je travaille sur un audit complet de la base SAP Business One de **GERVIFRAIS**.
Le Service Layer SAP est accessible depuis ce réseau local mais PAS depuis le cloud.

## CONNEXION SAP

```
URL      : https://185.57.12.2:40021/b1s/v1
CompanyDB: GERVIFRAIS
Username : GERJMG
Password : Tks$Ws74
TLS      : certificat self-signed → désactiver la vérif TLS
```

La connexion fonctionne via POST sur `/Login` avec le JSON :
```json
{"CompanyDB":"GERVIFRAIS","UserName":"GERJMG","Password":"Tks$Ws74"}
```
Le cookie `B1SESSION` retourné sert pour toutes les requêtes suivantes. La session expire après 30 min d'inactivité.

## CE QUE JE VEUX

Un **scraping exhaustif** de toute la base SAP B1 via le Service Layer REST API. L'objectif est un audit complet :
- **Financier** : factures clients/fournisseurs, avoirs, paiements, écritures comptables, plan comptable, budgets
- **Tarifaire** : listes de prix, prix spéciaux, remises, contrats cadres
- **Stock & logistique** : mouvements de stock, inventaires, lots, transferts, entrepôts
- **Commercial** : devis, commandes, bons de livraison, retours
- **RH** : employés, absences, départements
- **Référentiels** : articles, tiers (clients/fournisseurs), groupes, TVA, devises, commerciaux, etc.
- **CRM** : activités, contrats de service, campagnes

Chaque entité doit être paginée ($top/$skip, page de 20) et exportée en **CSV** dans un dossier `sap_export/`.

## ENTITÉS SAP À SCRAPER (liste non exhaustive, ajoute tout ce que tu trouves)

### Référentiels
CompanyInfo, Currencies, PaymentTermsTypes, VatGroups, FinancialPeriods, AccountSegmentations, Dimensions, ProfitCenters, DistributionRules, Projects, Warehouses, BankAccounts, HouseBankAccounts, ItemGroups, BusinessPartnerGroups, SalesPersons, ShippingTypes, PaymentMethods, Countries, Territories, UnitsOfMeasurement, UoMGroups, ItemProperties, UserFields, UserTables

### Tiers & Articles
BusinessPartners, Items, PriceLists, SpecialPrices, DiscountGroups, BlanketAgreements, ContactEmployees

### RH
EmployeesInfo, Departments, Branches, EmployeeAbsenceInfo

### Achats
PurchaseQuotations, PurchaseOrders, PurchaseDeliveryNotes, PurchaseInvoices, PurchaseCreditNotes, PurchaseReturns, PurchaseDownPayments

### Ventes
Quotations, Orders, DeliveryNotes, Invoices, CreditNotes, Returns, DownPayments

### Comptabilité & Trésorerie
IncomingPayments, VendorPayments, JournalEntries, ChartOfAccounts, Checks, Budgets, BudgetScenarios, RecurringTransactions, LandedCosts, WithholdingTaxCodes

### Stock
InventoryGenEntries, InventoryGenExits, StockTransfers, InventoryCountings, InventoryPostings, BatchNumberDetails, SerialNumberDetails, BinLocations, ProductionOrders

### CRM & Service
Activities, ActivityTypes, ServiceContracts, ServiceCalls, Queues, Campaigns

### Divers
Drafts, ApprovalRequests, DunningTerms

## NOTES TECHNIQUES SAP B1 SERVICE LAYER

- Pagination : `$top=20&$skip=0&$inlinecount=allpages` → le champ `odata.count` donne le total
- Tri historique : `$orderby=DocDate asc` pour les documents, `$orderby=ReferenceDate asc` pour JournalEntries
- Si une entité retourne 404, la skipper et passer à la suivante (certaines ne sont pas activées)
- Reconnexion automatique si 401 (session expirée)
- Les documents contiennent des `DocumentLines` imbriquées → les sérialiser en JSON dans le CSV ou les éclater en CSV séparés
- Champs custom Gervifrais : `U_Pays`, `U_GER_Marque`, `U_GER_Det_Condt`, `U_GER_UVC`, `U_GER_NB_BARQ_COLIS`
- Entrepôts : 000=A/C, 01=Stock, R1-R7=Stock projeté J+1 à J+7, SHOP=Boutique, ZZ/ZZX=Destruction

## INSTRUCTIONS

1. **Teste d'abord la connexion** avec un simple Login/Logout
2. **Scrape toutes les entités** listées ci-dessus (et toute autre entité que tu découvres)
3. **Exporte chaque entité en CSV** dans `sap_export/`
4. **Génère un fichier `_summary.csv`** listant chaque fichier, son nombre de lignes et sa taille
5. **Remonte le plus loin possible** dans l'historique (pas de filtre de date, prendre TOUT)
6. Le script peut être en Python (avec `requests`) ou en Node.js — peu importe tant que ça tourne

## APRÈS LE SCRAPING

Une fois les CSV générés, dis-moi la liste des fichiers et leur taille. Je les uploaderai ensuite dans une session cloud pour l'analyse et la génération de graphiques.
