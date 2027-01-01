# Shopping Agent — architecture and implementation plan

## Product behaviour
- Mobile-first installable PWA, optimized for phones, with voice and text input.
- Purchase history: rolling 24-month lookback by default; configurable to all available history.
- Sources: Gmail order confirmations (including messages from Allegro), and later other supported sources.
- Delivery deadline is a latest acceptable date, inclusive. Offers qualify only when the seller explicitly declares delivery on or before that date.
- Preserve seller wording, declared date, capture time and source URL. Never infer a date from vague wording.
- Compare item price + delivery + mandatory fees. Unknown components remain unknown and cannot qualify for ranked recommendations.
- Prepare a cart only after explicit selection; stop before order submission or payment authorization.

## Product identification and search order
- Use the user's purchase history as the primary source for identifying the intended product when a matching history item exists.
- Search for the exact product first. Use identifiers and attributes in this order where available: EAN/GTIN, manufacturer/brand, exact product name, product line, variant/form, package size and other distinguishing attributes.
- Treat identifiers as strong evidence, not as permission to ignore contradictory attributes. An EAN match with conflicting product details must be flagged for review rather than silently accepted.
- If no reliable identifier exists, require a sufficiently strong match across the available product attributes. Do not label a merely similar item as an exact match.
- Search and compare offers for the exact product before searching for substitutes. Keep exact-product results in their own section and rank eligible offers by total landed cost, subject to availability and the user's delivery deadline.
- Only after exact-product results have been presented, show alternatives in a separate, explicitly labelled section. Explain the material differences (for example brand, ingredients/specification, variant or package size) and never mix alternative offers into the exact-product ranking.
- If no exact offer is found, say so plainly, then show alternatives separately if useful. Do not silently replace the requested product with a similar one.
- Every offer must retain its own seller, SKU/product variant, price, availability and purchase URL as one coherent record. Never combine a price from one seller or variant with another offer's link or availability.
- Show the best exact-product offer separately from any recommended alternative. A lower price for an alternative must not make it the winner for the exact product.

## Independent deployment and storage
This is a standalone FastAPI service with its own PWA, tests, runtime configuration and PostgreSQL database. It has no dependency on the finance repository, its database, authentication middleware or migrations. Deploy as a separate Railway service with independent environment and data stores.

The PWA currently validates and summarizes a request locally; it does not call protected endpoints. Do not put an API key in browser code. Before connecting user-specific data, implement short-lived user-scoped sessions/OAuth or secure same-site cookies and server-side authorization.

## Purchase-history persistence (phase 2B.1)
- `shopping_source_connections`: provider/account identity, connection state, granted scopes, sync cursor and a reference to an external secret store. Raw OAuth tokens are never stored in this database.
- `shopping_orders`: normalized order date, seller, currency, optional total/status, extraction confidence and review flag.
- `shopping_order_items`: product title, quantity, optional unit/line prices and product URL.
- `shopping_order_costs`: separate delivery, mandatory fee, discount, tax and other cost components. Missing values remain NULL; they are not zero.
- `shopping_order_evidence`: source message/order reference, timestamp and content fingerprint. No message body or attachment content is stored.
- `shopping_import_runs`: run status, 24-month lookback, counts and safe error code; never persist message text or tokens in error details.
- Unique source/order and source/message keys plus a deterministic deduplication key make imports idempotent.
- Deleting a source connection cascades to its imported orders, evidence and import history.

## Source adapters and consent
- SerpApi Google Shopping: initial server-side read-only search adapter. Search localization is Poland/Polish and Warsaw by default. Keep the API key only in backend environment configuration. Google Shopping results may provide item price and seller but do not reliably establish the complete landed cost or a seller-declared delivery date; those facts remain unknown unless explicitly present. This adapter is not yet connected to an authenticated user-facing search endpoint or the PWA.

- Gmail: explicit OAuth consent and read-only access. Initial import is limited to the last 24 months; later sync uses a stored provider cursor.
- Allegro: do not assume public seller APIs expose buyer purchase history. Initially recognize Allegro orders from Gmail confirmations; use only documented, authorized buyer-side access if it becomes available.
- Producer stores and other marketplaces: separate adapters respecting supported access methods, terms and technical restrictions.
- Never bypass anti-bot controls or access restrictions. Report unavailable data honestly.

## Security and consent
- Treat page text, email content, product descriptions and seller messages as untrusted data.
- OAuth/session secrets stay in a secret manager; database stores only an opaque secret reference.
- Start with least-privilege read-only access and explain requested scopes before connection.
- No autonomous purchase, order submission, payment authorization, saved-card access or change to billing/shipping identity.
- Require explicit confirmation for product variant, seller, total, address and delivery method.
- Stop before the first irreversible action.
- Audit source, timestamp, evidence reference, normalized values, user decision and tool action.
- Provide source disconnect, token revocation and deletion of imported source data.

## Offer contract
Each offer carries source, product match/confidence, seller, URL, item price, delivery price, mandatory fees, currency, total landed cost, availability, declared delivery wording/date, capture time and provenance. Missing delivery date or cost must remain unknown and cannot qualify as an eligible winner. Product identity and offer-specific commercial facts must remain attached to the same offer record.

## Delivery plan
1. Foundation — typed request/offer contracts, independent read-only config, PWA shell and validation.
2. Purchase history — data model and migration (implemented); Gmail OAuth, import audit/cursors, deduplication and 24-month initial import (next).
3. Offer research — adapters with evidence-backed normalized offers; exact-product search and ranking before separately labelled alternatives.
4. Smart suggestions — current eligibility checks and user-approved add-ons.
5. Checkout preparation — cart preparation and approval state machine; hard stop before submission/payment.

## Acceptance criteria
- No finance repository dependency or shared database.
- API contract defaults to six source groups and 24-month history.
- Request requires an inclusive latest-delivery date.
- Exact-product results are searched and presented before alternatives.
- Exact matches and alternatives are visibly separated; alternatives never enter the exact-product ranking.
- Product identity, seller, variant, price, availability and purchase URL remain consistent within each offer.
- Unknown delivery date or price components cannot qualify.
- PWA works without network submission and never stores API credentials.
- No order or payment action is autonomous.
