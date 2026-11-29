"use strict";

const MetaReadback = (() => {
  // The raw Ed25519 key is pinned separately in portal/walidacja-incydenty/piny-v2/observer.pem.
  // Self-hosted sites may provision their own independently trusted pin in a meta tag.
  const publicOrigin = "https://preview-dcfc7772539816cf.up.railway.app";
  const publicObserverPin = "WtMXVMIuJq3udgVoo7O5+F9ZvtqCNs2wp7KzLfr2Emw=";
  const responseDomain = "meta-bom/portal-http-readback/1\0";
  const base64Bytes = encoded => Uint8Array.from(atob(encoded), c => c.charCodeAt(0));

  async function verifyBytes(bytes, signature, publicKey) {
    const pin = location.origin === publicOrigin ? publicObserverPin :
      document.querySelector('meta[name="metabom-observer-pin"]')?.content;
    if (!pin) return "Brak przypiętego klucza tej instalacji. Dostępny jest surowy odczyt do sprawdzenia poza przeglądarką.";
    if ((publicKey !== undefined && publicKey !== pin) || !signature) throw new Error("Klucz świadka lub podpis odczytu nie odpowiada tej instalacji.");
    if (!globalThis.crypto?.subtle) return "Weryfikacja podpisu wymaga HTTPS lub localhost i przeglądarki z Ed25519.";
    let key;
    try {
      key = await crypto.subtle.importKey("raw", base64Bytes(pin), "Ed25519", false, ["verify"]);
    } catch (error) {
      if (error.name === "NotSupportedError") return "Ta przeglądarka wymaga weryfikacji pliku poza portalem.";
      throw error;
    }
    // Verify the whole response, including the assessment, before using parsed numbers.
    // Canonicalizing the parsed envelope in JS would lose nanosecond timestamps.
    const message = await new Blob([responseDomain, bytes]).arrayBuffer();
    if (!await crypto.subtle.verify("Ed25519", key, base64Bytes(signature), message)) {
      throw new Error("Podpis odczytu jest niezgodny z otrzymanymi bajtami.");
    }
    return null;
  }

  async function verifyCase(packet, id, challenge) {
    const doc = packet.data?.evidence;
    if (doc?.case_id !== id || doc.proof?.challenge !== challenge || packet.data?.assessment?.case_id !== id ||
        typeof doc.proof?.signature !== "string" || typeof doc.proof.public_key !== "string") {
      throw new Error("Odczyt nie odpowiada tej sprawie i bieżącemu zapytaniu.");
    }
    return verifyBytes(packet.bytes, packet.signature, doc.proof.public_key);
  }

  return {verifyBytes, verifyCase};
})();
