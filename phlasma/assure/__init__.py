"""phlasma.assure: the part of PHLASMA a customer signs off against. Seal an evidence record, verify it offline (hashes,
internal consistency, optional re-run), render it as one self-contained HTML page, scan inputs for data-handling
markings, audit licences and write an SBOM. Nothing here needs a network. `phlasma assure schema` lists the verbs."""
from .verbs import VERBS  # noqa: F401
