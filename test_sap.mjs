import { sap } from "./sap-gervifrais-standalone.mjs";

try {
  await sap.login();
  console.log("CONNEXION OK");
  await sap.logout();
  console.log("LOGOUT OK");
} catch(e) {
  console.error("ERREUR:", e.message);
}
