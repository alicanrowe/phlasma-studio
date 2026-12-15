# Export control and CMMC: basics

Not legal advice. Written so alican can walk into a conversation with counsel or a buyer's security team prepared.
Rules change; check dates before relying on any of this.

## Position the product takes
- General-purpose design and analysis software for platforms and robots. It contains no weapon, munition or controlled-design data.
- **Public, unclassified inputs only.** The record carries a declared data class, per-input provenance, and a tripwire scan for
  classification, CUI, ITAR/EAR and distribution-statement markings. The scan is a tripwire, not a review.
- No imitation of, or claimed affiliation with, any company or program.
- Runs on the customer's own systems. Customer data never reaches us.

## Export control (US)
- **ITAR** controls defense articles and technical data on the USML. Generic software is not automatically a defense article, but
  *designs a customer makes with it* may be technical data. That is the customer's to classify; the record's marking scan helps them notice.
- **EAR** classifies software by ECCN or EAR99. The only cryptography here is the optional Ed25519 signing (`[sign]`). Whether
  that, or the product as a whole, needs a classification (self-classification, a CCATS, or a license exception) is a question for an export counsel before any shipment outside the US or to a foreign person.
- Until classified: do not ship, demo or give access to foreign persons, and do not host the product where foreign persons can pull it.
  The repository is public today, which already counts as publication of that code; confirm what that means with counsel before adding
  anything beyond it.

## CMMC / DFARS (what a buyer will ask)
- Contractors handling **FCI** need CMMC Level 1 (15 practices, FAR 52.204-21, annual self-assessment in SPRS). Handling **CUI**
  needs Level 2 (NIST SP 800-171, 110 controls). CMMC requirements are being phased into contracts from late 2025; confirm current dates.
- Because PHLASMA runs on the buyer's systems, their CUI never touches us, which keeps our scope small. They will still ask for:
  an SBOM (`assure licenses`), a secure-development statement (NIST SP 800-218 SSDF), a vulnerability disclosure contact, patch cadence,
  and hash-verified, offline-installable releases (`tools/airgap_bundle.py`).
- **Done:** `SECURITY.md` (private vulnerability reporting), `SSDF.md` self-assessment, signed-manifest release bundles. **Not done:** SSDF attestation, a customer-facing security contact address, a pen test, any formal CMMC assessment of the LLC.

## Only alican can do these
SAM.gov full registration and a CAGE code (UEI exists, entity registration unfinished); an SPRS entry; an export-classification
opinion from counsel; deciding open-core vs private fork; pricing and contract terms; a security contact address; outreach to either company.
