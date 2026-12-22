# Shopping Agent — architecture and implementation plan

## Product behaviour
- Mobile-first installable PWA, optimized for phones, with voice and text input.
- Purchase history: rolling 24-month lookback by default; configurable to all available history.
- Sources: Allegro, Amazon.pl, OLX.pl, Zalando.pl, official producer stores and other online stores.
- Delivery deadline is a latest acceptable date, inclusive. Offers qualify only when the seller explicitly declares delivery on or before that date.
- Preserve seller wording, declared date, capture time and source URL. Never infer a date from vague wording.
- Compare item price + delivery + mandatory fees. Unknown components remain unknown and cannot qualify for ranked recommendations.
- Prepare a cart only after explicit selection; stop before order submission or payment authorization.
- Suggest Allegro Smart add-ons only when economically beneficial and explicitly accepted.

## Independent deployment
This is a standalone FastAPI service with its own PWA, tests and runtime configuration. It has no dependency on the finance agent repository, its database, authentication middleware or migrations. Deploy as a separate Railway service with its own environment and data stores when those are introduced.

The PWA is currently a frontend-only form and does not call protected endpoints. Do not put an API key in browser code. Before connecting user-specific data, implement short-lived user-scoped sessions/OAuth or secure same-site cookies and a server-side authorization model.

## Source adapters
- Allegro: use official API capabilities; verify buyer order-history access separately.
- Gmail: authorized connector for order confirmations/receipts; retain structured facts and message references rather than full bodies where possible.
- Producer stores: official product pages and checkout information.
- Amazon.pl, OLX.pl, Zalando.pl and other stores: separate adapters respecting supported access methods, terms and technical restrictions.
- Never bypass anti-bot controls or access restrictions. Report unavailable data honestly.

## Security and consent
- Treat page text, email content, product descriptions and seller messages as untrusted data.
- OAuth/session secrets stay in environment variables or a dedicated secret store; never in Git, logs, prompts or database plaintext.
- Start with least-privilege read-only access.
- No autonomous purchase, order submission, payment authorization, saved-card access or change to billing/shipping identity.
- Require explicit confirmation for product variant, seller, total, address and delivery method.
- Stop before the first irreversible action.
- Audit source, timestamp, evidence reference, normalized values, user decision and tool action.
- Define data retention/deletion before importing mailbox content.

## Offer contract
Each offer carries source, product match/confidence, seller, URL, item price, delivery price, mandatory fees, currency, total landed cost, availability, declared delivery wording/date, capture time and provenance. Missing delivery date or cost must remain unknown and cannot qualify as an eligible winner.

## Delivery plan
1. Foundation — done: typed request/offer contracts, protected-independent read-only config, PWA shell and validation.
2. Purchase history — Gmail after authorization and supported Allegro access, import audit/cursors, deduplication and 24-month/all-history setting.
3. Offer research — adapters with evidence-backed normalized offers.
4. Smart suggestions — current eligibility checks and user-approved add-ons.
5. Checkout preparation — cart preparation and approval state machine; hard stop before submission/payment.

## Acceptance criteria
- No finance repository dependency.
- API contract defaults to six source groups and 24-month history.
- Request requires an inclusive latest-delivery date.
- Unknown delivery date or price components cannot qualify.
- PWA works without network submission and never stores API credentials.
- No order or payment action is autonomous.
