import { useEffect, useMemo, useState } from "react";
import {
  CalendarDays, Check, ChevronDown, Clock3, LogIn, LogOut, Mail, Mic, PackageCheck, Search, ShoppingBag, Sparkles, X,
} from "lucide-react";

type SourceId = "allegro" | "amazon" | "olx" | "zalando" | "producer" | "ceneo" | "pepper" | "other";
type Lookback = "24" | "all";
type AuthState = { status: "loading" | "signed-out" | "signed-in" | "error"; email?: string };
type HistoryMatch = {
  item_id: number; title: string; quantity: string; unit_price: string | null;
  line_total: string | null; currency: string; condition: string; product_url: string | null;
  order_id: number; ordered_at: string | null; seller_name: string | null; order_status: string;
};

type ShoppingOffer = { title: string; seller_name: string | null; product_url: string | null; item_price: string | null; currency: string | null; delivery_price: string | null; delivery_text: string | null; match_quality: string; availability: string; comparable_total: string | null; };
type PepperDeal = { title: string; description: string; link: string; match_quality: string; };
type GroupedSearch = { query: string; offer_query: string; provider: string; last_purchase: HistoryMatch | null; history_matches: HistoryMatch[]; history_match_count: number; last_seller_offers: ShoppingOffer[]; shopping_offers: ShoppingOffer[]; manufacturer_offers: ShoppingOffer[]; manufacturer_offers_status: string; pepper_deals: PepperDeal[]; similar_products: ShoppingOffer[]; selected_sources: SourceId[]; source_status: Record<SourceId, string>; };
function OfferCard({ offer }: { offer: ShoppingOffer }) {
  return <article className="history-result offer-result">
    <strong>{offer.title}</strong>
    <p><span className="match-label">{offer.match_quality === "exact" ? "Dokładny produkt" : offer.match_quality === "strong" ? "Silne dopasowanie" : offer.match_quality === "similar" ? "Podobny produkt" : "Do weryfikacji"}</span> · {offer.seller_name || "Sprzedawca nieznany"} · {offer.item_price ? offer.item_price + " " + (offer.currency || "") : "Cena nieznana"}</p>
    <p>Dostawa: {offer.delivery_price !== null ? offer.delivery_price + " " + (offer.currency || "") : offer.delivery_text || "Koszt niepotwierdzony"} · Dostępność: {offer.availability === "available" ? "Dostępny" : offer.availability === "unavailable" ? "Niedostępny" : "Nieznana"}</p>
    {offer.product_url && <a href={offer.product_url} target="_blank" rel="noreferrer">Otwórz ofertę</a>}
  </article>;
}

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/$/, "");
const SOURCES: { id: SourceId; label: string; detail: string }[] = [
  { id: "allegro", label: "Allegro", detail: "Marketplace" },
  { id: "amazon", label: "Amazon", detail: "Marketplace" },
  { id: "olx", label: "OLX", detail: "Ogłoszenia" },
  { id: "zalando", label: "Zalando", detail: "Moda i obuwie" },
  { id: "producer", label: "Sklepy producentów", detail: "Oficjalne sklepy" },
  { id: "ceneo", label: "Ceneo.pl", detail: "Porównywarka cen" },
  { id: "pepper", label: "Pepper.pl", detail: "Promocje i okazje" },
  { id: "other", label: "Google Shopping", detail: "Oferty z wyszukiwarki Google" },
];

function localDateString(date: Date) {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

type SpeechRecognitionResultEvent = Event & { results: { [index: number]: { [index: number]: { transcript: string } } } };
type SpeechRecognitionErrorEvent = Event & { error: string };
type BrowserSpeechRecognition = {
  lang: string; interimResults: boolean; maxAlternatives: number;
  onresult: ((event: SpeechRecognitionResultEvent) => void) | null;
  onerror: ((event: SpeechRecognitionErrorEvent) => void) | null;
  onend: (() => void) | null; start(): void; stop(): void;
};
type SpeechRecognitionConstructor = new () => BrowserSpeechRecognition;
declare global {
  interface Window { SpeechRecognition?: SpeechRecognitionConstructor; webkitSpeechRecognition?: SpeechRecognitionConstructor; }
}

export default function ShoppingApp() {
  const today = useMemo(() => localDateString(new Date()), []);
  const [instruction, setInstruction] = useState("");
  const [deadline, setDeadline] = useState("");
  const [lookback, setLookback] = useState<Lookback>("24");
  const [selectedSources, setSelectedSources] = useState<SourceId[]>(SOURCES.map((source) => source.id));
  const [listening, setListening] = useState(false);
  const [voiceMessage, setVoiceMessage] = useState("");
  const [error, setError] = useState("");
  const [prepared, setPrepared] = useState(false);
  const [recognition, setRecognition] = useState<BrowserSpeechRecognition | null>(null);
  const [auth, setAuth] = useState<AuthState>({ status: "loading" });
  const [authMessage, setAuthMessage] = useState("");
  const [groupedResults, setGroupedResults] = useState<GroupedSearch | null>(null);
  const [selectedSellerFilters, setSelectedSellerFilters] = useState<string[]>([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState("");
  const [frontendRevision, setFrontendRevision] = useState("ustalam…");
  const [gmailSyncing, setGmailSyncing] = useState(false);
  const [gmailSyncMessage, setGmailSyncMessage] = useState("");

  const refreshAuth = async (retryUnauthorized = false) => {
    try {
      // The session cookie may become available just after the OAuth callback
      // redirects back to the PWA. Retry a few times only on that return path.
      const attempts = retryUnauthorized ? 4 : 1;
      for (let attempt = 0; attempt < attempts; attempt += 1) {
        const response = await fetch(API_BASE_URL + "/api/auth/me", { credentials: "include" });
        if (response.status === 401) {
          if (attempt + 1 < attempts) {
            await new Promise((resolve) => window.setTimeout(resolve, 300));
            continue;
          }
          setAuth({ status: "signed-out" });
          return;
        }
        if (!response.ok) throw new Error("Auth status unavailable");
        const data = await response.json() as { authenticated: boolean; email?: string };
        setAuth(data.authenticated && data.email
          ? { status: "signed-in", email: data.email }
          : { status: "signed-out" });
        return;
      }
    } catch {
      setAuth({ status: "error" });
      setAuthMessage("Nie udało się sprawdzić sesji. Odśwież stronę lub spróbuj ponownie.");
    }
  };

  useEffect(() => {
    fetch("/build-info.json", { cache: "no-store" })
      .then((response) => response.ok ? response.json() as Promise<{ commit?: string }> : Promise.reject())
      .then((info) => setFrontendRevision(info.commit && info.commit !== "unknown" ? info.commit.slice(0, 7) : "nieznany"))
      .catch(() => setFrontendRevision("niedostępny"));
  }, []);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const returnedFromGoogle = params.get("login") === "success";
    if (returnedFromGoogle) {
      setAuthMessage("Logowanie Google zakończone powodzeniem.");
      window.history.replaceState({}, "", window.location.pathname);
    }
    void refreshAuth(returnedFromGoogle);
  }, []);

  const startGoogleLogin = () => {
    window.location.assign(API_BASE_URL + "/api/auth/google");
  };

  const logout = async () => {
    setAuthMessage("");
    try {
      const response = await fetch(API_BASE_URL + "/api/auth/logout", {
        method: "POST",
        credentials: "include",
      });
      if (!response.ok && response.status !== 204) throw new Error("Logout failed");
      setAuth({ status: "signed-out" });
      setAuthMessage("Wylogowano.");
    } catch {
      setAuthMessage("Nie udało się wylogować. Spróbuj ponownie.");
    }
  };

  const syncGmailPurchases = async () => {
    setGmailSyncing(true);
    setGmailSyncMessage("");
    try {
      const response = await fetch(API_BASE_URL + "/api/connections/gmail/sync", {
        method: "POST", credentials: "include",
      });
      const data = await response.json() as { orders_found?: number; orders_created?: number; orders_skipped_existing?: number; products_created?: number; detail?: string };
      if (response.status === 401) throw new Error("Sesja wygasła. Zaloguj się ponownie.");
      if (response.status === 409) throw new Error(data.detail || "Połącz konto Gmail przed synchronizacją.");
      if (!response.ok) throw new Error(data.detail || "Synchronizacja Gmail nie powiodła się.");
      setGmailSyncMessage(`Synchronizacja zakończona. Zamówienia: ${data.orders_created || 0} nowych, ${data.orders_skipped_existing || 0} już znanych. Dodane produkty: ${data.products_created || 0}.`);
    } catch (error) {
      setGmailSyncMessage(error instanceof Error ? error.message : "Wystąpił błąd synchronizacji.");
    } finally { setGmailSyncing(false); }
  };

  const toggleSource = (id: SourceId) => {
    setSelectedSources((current) => current.includes(id) ? current.filter((source) => source !== id) : [...current, id]);
    setPrepared(false);
  };

  const startVoiceInput = () => {
    const Recognition = window.SpeechRecognition ?? window.webkitSpeechRecognition;
    if (!Recognition) {
      setVoiceMessage("Ta przeglądarka nie obsługuje dyktowania. Możesz wpisać zapytanie ręcznie.");
      return;
    }
    const nextRecognition = new Recognition();
    nextRecognition.lang = "pl-PL";
    nextRecognition.interimResults = false;
    nextRecognition.maxAlternatives = 1;
    nextRecognition.onresult = (event) => {
      const transcript = event.results[0][0].transcript;
      setInstruction((current) => current ? `${current} ${transcript}` : transcript);
      setPrepared(false);
      setVoiceMessage("Dodano tekst z dyktowania. Sprawdź go przed przygotowaniem zapytania.");
    };
    nextRecognition.onerror = (event) => {
      setVoiceMessage(event.error === "not-allowed"
        ? "Brak zgody na dostęp do mikrofonu. Włącz ją w ustawieniach przeglądarki."
        : "Nie udało się rozpoznać mowy. Spróbuj ponownie lub wpisz tekst.");
      setListening(false);
    };
    nextRecognition.onend = () => setListening(false);
    setRecognition(nextRecognition);
    setVoiceMessage("Mów teraz — po zakończeniu sprawdź rozpoznany tekst.");
    setListening(true);
    try { nextRecognition.start(); } catch {
      setListening(false);
      setVoiceMessage("Nie udało się uruchomić mikrofonu. Spróbuj ponownie.");
    }
  };

  const prepareRequest = (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError("");
    if (instruction.trim().length < 3) { setError("Opisz, czego szukasz (co najmniej 3 znaki)."); return; }
    if (!deadline) { setError("Wybierz najpóźniejszy akceptowalny termin dostawy."); return; }
    if (selectedSources.length === 0) { setError("Wybierz przynajmniej jedno źródło ofert."); return; }
    setPrepared(true);
  };

  const sourceNames = SOURCES.filter((source) => selectedSources.includes(source.id)).map((source) => source.label);

  const googleOfferGroups = useMemo(() => {
    const offers = groupedResults?.shopping_offers ?? [];
    const seenUrls = new Set<string>();
    const uniqueOffers = offers.filter((offer) => {
      const url = offer.product_url?.trim().toLowerCase();
      if (!url) return true;
      if (seenUrls.has(url)) return false;
      seenUrls.add(url);
      return true;
    });
    const groups = new Map<string, ShoppingOffer[]>();
    for (const offer of uniqueOffers) {
      const seller = offer.seller_name?.trim() || "Sprzedawca nieznany";
      const key = seller.toLocaleLowerCase("pl-PL");
      const current = groups.get(key) ?? [];
      current.push(offer);
      groups.set(key, current);
    }
    const qualityOrder: Record<string, number> = { exact: 0, strong: 1, similar: 2 };
    return [...groups.entries()]
      .map(([key, groupOffers]) => ({
        key,
        seller: groupOffers[0].seller_name?.trim() || "Sprzedawca nieznany",
        offers: [...groupOffers].sort((a, b) => (qualityOrder[a.match_quality] ?? 3) - (qualityOrder[b.match_quality] ?? 3)),
      }))
      .filter((group) => selectedSellerFilters.length === 0 || selectedSellerFilters.includes(group.key))
      .sort((a, b) => a.seller.localeCompare(b.seller, "pl"));
  }, [groupedResults, selectedSellerFilters]);

  const searchPurchaseHistory = async () => {
    setHistoryLoading(true);
    setHistoryError("");
    setGroupedResults(null);
    try {
      const params = new URLSearchParams({ q: instruction.trim() });
      if (lookback === "24") params.set("history_lookback_months", "24");
      selectedSources.forEach((source) => params.append("sources", source));
      const response = await fetch(API_BASE_URL + "/api/shopping/search?" + params.toString(), { credentials: "include" });
      if (response.status === 401) throw new Error("Sesja wygasła. Zaloguj się ponownie.");
      if (response.status === 403) throw new Error("Historia zakupów nie jest dostępna dla tego konta Google.");
      if (!response.ok) throw new Error("Nie udało się wykonać wyszukiwania.");
      setGroupedResults(await response.json() as GroupedSearch);
    } catch (error) {
      setHistoryError(error instanceof Error ? error.message : "Wystąpił nieznany błąd.");
    } finally { setHistoryLoading(false); }
  };

    return (
    <main className="app-shell">
      <header className="topbar">
        <a className="brand" href="./" aria-label="Shopping Agent — strona główna">
          <span className="brand-mark"><ShoppingBag size={21} strokeWidth={2.2} /></span>
          <span>shopping<span className="brand-light">agent</span></span>
        </a>
        <div className="topbar-actions">
          {auth.status === "loading" && <span className="auth-status">Sprawdzam sesję…</span>}
          {auth.status === "signed-in" && <>
            <span className="auth-status signed-in">{auth.email}</span>
            <button className="auth-button secondary" type="button" onClick={syncGmailPurchases} disabled={gmailSyncing}>
              <Mail size={15} /> {gmailSyncing ? "Synchronizuję…" : "Aktualizuj zakupy z Gmail"}
            </button>
            <button className="auth-button secondary" type="button" onClick={logout}><LogOut size={15} /> Wyloguj</button>
          </>}
          {(auth.status === "signed-out" || auth.status === "error") && (
            <button className="auth-button" type="button" onClick={startGoogleLogin}><LogIn size={16} /> Zaloguj przez Google</button>
          )}
          <span className="beta-pill"><span /> WERSJA ROBOCZA</span>
        </div>
      </header>
      {authMessage && <p className="auth-message" role="status">{authMessage}</p>}
      {gmailSyncMessage && <p className="auth-message" role="status">{gmailSyncMessage}</p>}
      <section className="intro">
        <div className="eyebrow"><Sparkles size={14} /> TWÓJ ASYSTENT ZAKUPOWY</div>
        <h1>Znajdź to,<br /><em>czego szukasz.</em></h1>
        <p>Opisz produkt, wybierz źródła i określ termin dostawy. Resztą zajmie się Shopping Agent.</p>
      </section>
      <form className="search-card" onSubmit={prepareRequest}>
        <div className="section-heading">
          <span className="step-number">01</span>
          <div><h2>Czego potrzebujesz?</h2><p>Podaj nazwę, model lub opisz swoje wymagania.</p></div>
        </div>
        <label className="field-label" htmlFor="shopping-instruction">Szukam</label>
        <div className="prompt-wrap">
          <textarea id="shopping-instruction" value={instruction}
            onChange={(event) => { setInstruction(event.target.value); setPrepared(false); }}
            placeholder="Np. słuchawki bezprzewodowe z redukcją szumów, do 700 zł…"
            rows={4} maxLength={2000} />
          <div className="prompt-footer">
            <span>{instruction.length}/2000</span>
            <button className={`voice-button ${listening ? "is-listening" : ""}`} type="button"
              onClick={() => listening ? recognition?.stop() : startVoiceInput()}
              aria-label={listening ? "Zakończ dyktowanie" : "Dyktuj zapytanie"}>
              {listening ? <span className="voice-pulse" /> : <Mic size={17} />}
              {listening ? "Nasłuchiwanie…" : "Dyktuj"}
            </button>
          </div>
        </div>
        {voiceMessage && <p className="helper-message" role="status">{voiceMessage}</p>}
        <div className="form-divider" />
        <div className="section-heading compact">
          <span className="step-number">02</span>
          <div><h2>Gdzie szukać?</h2><p>Możesz zaznaczyć kilka źródeł.</p></div>
        </div>
        <div className="source-grid">
          {SOURCES.map((source) => {
            const checked = selectedSources.includes(source.id);
            return <button className={`source-option ${checked ? "selected" : ""}`} key={source.id}
              type="button" aria-pressed={checked} onClick={() => toggleSource(source.id)}>
              <span className="source-check">{checked && <Check size={13} strokeWidth={3} />}</span>
              <span className="source-copy"><strong>{source.label}</strong><small>{source.detail}</small></span>
            </button>;
          })}
        </div>
        <div className="form-divider" />
        <div className="section-heading compact">
          <span className="step-number">03</span>
          <div><h2>Historia zakupów</h2><p>Wykorzystaj wcześniejsze zakupy, by lepiej dopasować wyniki.</p></div>
        </div>
        <div className="history-options" role="radiogroup" aria-label="Zakres historii zakupów">
          <button type="button" className={`history-option ${lookback === "24" ? "selected" : ""}`} role="radio"
            aria-checked={lookback === "24"} onClick={() => { setLookback("24"); setPrepared(false); }}>
            <span className="radio-dot" /><span><strong>Ostatnie 24 miesiące</strong><small>Ustawienie domyślne</small></span>
          </button>
          <button type="button" className={`history-option ${lookback === "all" ? "selected" : ""}`} role="radio"
            aria-checked={lookback === "all"} onClick={() => { setLookback("all"); setPrepared(false); }}>
            <span className="radio-dot" /><span><strong>Cała dostępna historia</strong><small>Bez ograniczenia czasu</small></span>
          </button>
        </div>
        <div className="form-divider" />
        <div className="section-heading compact">
          <span className="step-number">04</span>
          <div><h2>Termin dostawy</h2><p>Jaki jest najpóźniejszy akceptowalny termin?</p></div>
        </div>
        <label className="field-label" htmlFor="delivery-deadline">Dostarcz najpóźniej do</label>
        <div className="date-wrap">
          <CalendarDays size={19} />
          <input id="delivery-deadline" type="date" min={today} value={deadline}
            onChange={(event) => { setDeadline(event.target.value); setPrepared(false); }} required />
          <ChevronDown className="date-chevron" size={16} />
        </div>
        <p className="date-note"><Clock3 size={14} /> Uwzględnimy oferty z dostawą w tym dniu lub wcześniej. Nie będziemy zgadywać daty na podstawie ogólnych opisów wysyłki.</p>
        {error && <p className="error-message" role="alert"><X size={15} />{error}</p>}
        <button className="submit-button" type="submit">Przygotuj zapytanie <Search size={18} /></button>
      </form>
      {prepared && <section className="prepared-card" aria-live="polite">
        <div className="prepared-icon"><PackageCheck size={22} /></div>
        <div className="prepared-content">
          <h2>Zapytanie jest gotowe</h2>
          <p>Sprawdź podsumowanie przed przejściem do wyszukiwania.</p>
          <div className="summary-row"><span>Produkt</span><strong>{instruction}</strong></div>
          <div className="summary-row"><span>Źródła</span><strong>{sourceNames.join(", ")}</strong></div>
          <div className="summary-row"><span>Historia</span><strong>{lookback === "24" ? "24 miesiące" : "Cała dostępna"}</strong></div>
          <div className="summary-row"><span>Termin</span><strong>{new Date(`${deadline}T12:00:00`).toLocaleDateString("pl-PL")}</strong></div>
          <div className="notice"><strong>Wybrane źródła zostaną przekazane do wyszukiwania.</strong> Pepper jest przeszukiwany przez publiczny kanał RSS. Pozostałe źródła będą uruchamiane zgodnie z dostępnymi integracjami.</div>
          <button className="submit-button" type="button" onClick={searchPurchaseHistory} disabled={historyLoading}>
            {historyLoading ? "Szukam produktów i ofert…" : "Wyszukaj produkty i oferty"} <Search size={18} />
          </button>
          {historyError && <p className="error-message" role="alert">{historyError}</p>}
          {groupedResults && <div className="grouped-results" aria-live="polite">
            <section className="result-group"><h3>01 · Zakupy znalezione w historii ({groupedResults.history_match_count})</h3>
              {groupedResults.history_matches.length ? groupedResults.history_matches.map((purchase) => <article className="history-result" key={purchase.item_id}>
                <strong>{purchase.title}</strong>
                <p>{purchase.seller_name || "Sprzedawca nieznany"} · {purchase.ordered_at ? new Date(purchase.ordered_at).toLocaleDateString("pl-PL") : "Data nieznana"}</p>
                <p>Ilość: {purchase.quantity} · Historyczna cena: {purchase.line_total ? purchase.line_total + " " + purchase.currency : "Nieznana"}</p>
                {purchase.product_url && <a href={purchase.product_url} target="_blank" rel="noreferrer">Otwórz historyczny produkt</a>}
              </article>) : <p>Brak pasującego zakupu w wybranym zakresie historii.</p>}
            </section>
            <section className="result-group"><h3>Źródła wyszukiwania</h3>
              {SOURCES.map((source) => <p key={source.id}>{source.label}: {groupedResults.source_status[source.id] === "searched" || groupedResults.source_status[source.id] === "found" ? "sprawdzono" : groupedResults.source_status[source.id] === "no_results" ? "brak pasujących wyników" : groupedResults.source_status[source.id] === "temporarily_unavailable" ? "chwilowo niedostępne" : groupedResults.source_status[source.id] === "not_selected" ? "wyłączone" : groupedResults.source_status[source.id] === "not_integrated" ? "integracja jeszcze niedostępna" : groupedResults.source_status[source.id] || "status nieznany"}</p>)}
            </section>
            {groupedResults.source_status.other !== "not_selected" && (
              <section className="result-group"><h3>02 · Aktualne oferty Google Shopping ({groupedResults.shopping_offers.length})</h3>
              {groupedResults.shopping_offers.length ? <>
                <p className="offer-summary">Znaleziono {groupedResults.shopping_offers.length} wyników · pogrupowano według sprzedawcy.</p>
                <div className="seller-filter-label">Filtruj sprzedawców</div>
                <details className="seller-filter-panel">
                  <summary>{selectedSellerFilters.length === 0 ? "Wszyscy sprzedawcy" : `Wybrano: ${selectedSellerFilters.length}`}</summary>
                  <div className="seller-filter-actions">
                    <button type="button" onClick={() => setSelectedSellerFilters([])}>Wszyscy</button>
                    <button type="button" onClick={() => setSelectedSellerFilters([...new Set(groupedResults.shopping_offers.map((offer) => (offer.seller_name?.trim() || "Sprzedawca nieznany").toLocaleLowerCase("pl-PL")))])}>Zaznacz wszystkich</button>
                  </div>
                  {[...new Map(groupedResults.shopping_offers.map((offer) => {
                    const name = offer.seller_name?.trim() || "Sprzedawca nieznany";
                    return [name.toLocaleLowerCase("pl-PL"), name] as const;
                  })).entries()].sort((a, b) => a[1].localeCompare(b[1], "pl")).map(([key, name]) => <label className="seller-filter-option" key={key}>
                    <input type="checkbox" checked={selectedSellerFilters.includes(key)}
                      onChange={(event) => setSelectedSellerFilters((current) => event.target.checked ? [...current, key] : current.filter((item) => item !== key))} />
                    <span>{name}</span>
                  </label>)}
                </details>
                {googleOfferGroups.map((group) => <div className="seller-group" key={group.key}>
                  <h4>{group.seller} <span>({group.offers.length})</span></h4>
                  {group.offers.map((offer, index) => <OfferCard key={offer.product_url || group.key + index} offer={offer} />)}
                </div>)}
              </> : <p>{groupedResults.source_status.other === "temporarily_unavailable" ? "Google Shopping jest chwilowo niedostępny. Spróbuj ponownie później; pozostałe źródła i historia zakupów są nadal dostępne." : "Google Shopping nie znalazł ofert pasujących do tego zapytania."}</p>}
            </section>
            )}
            
            {groupedResults.source_status.other !== "not_selected" && (
              <section className="result-group"><h3>03 · Oferty ostatniego sprzedawcy</h3>
              {groupedResults.last_seller_offers.length ? groupedResults.last_seller_offers.map((offer, index) => <OfferCard key={offer.product_url || index} offer={offer} />) : <p>Nie znaleziono ofert tego sprzedawcy w aktualnych wynikach Google Shopping.</p>}
            </section>
            )}
            
            {groupedResults.source_status.producer !== "not_selected" && (
              <section className="result-group"><h3>04 · Oficjalny sklep producenta</h3>
              {groupedResults.manufacturer_offers.length ? groupedResults.manufacturer_offers.map((offer, index) => <OfferCard key={offer.product_url || index} offer={offer} />) : <p>{groupedResults.manufacturer_offers_status === "temporarily_unavailable" ? "Wyszukiwanie sklepu producenta jest chwilowo niedostępne. Pozostałe wyniki wyszukiwania działają normalnie." : groupedResults.manufacturer_offers_status === "not_verified" ? "Nie udało się wiarygodnie potwierdzić oficjalnej domeny producenta." : "Nie znaleziono pasującego produktu w oficjalnym sklepie producenta."}</p>}
            </section>
            )}
            
            {groupedResults.source_status.pepper !== "not_selected" && (
              <section className="result-group"><h3>05 · Okazje Pepper ({groupedResults.pepper_deals.length})</h3>
              {groupedResults.pepper_deals.length ? groupedResults.pepper_deals.map((deal, index) => <article className="history-result offer-result" key={deal.link || index}>
                <strong>{deal.title}</strong>
                {deal.description && <p>{deal.description}</p>}
                <a href={deal.link} target="_blank" rel="noreferrer">Otwórz okazję na Pepper</a>
              </article>) : <p>{groupedResults.source_status.pepper === "temporarily_unavailable" ? "Kanał RSS Pepper jest chwilowo niedostępny." : groupedResults.source_status.pepper === "no_results" ? "Nie znaleziono pasujących okazji w aktualnym kanale RSS Pepper." : "Pepper nie został wybrany do wyszukiwania."}</p>}
            </section>
            )}
            
            <section className="result-group"><h3>06 · Podobne i niezweryfikowane produkty</h3>
              {groupedResults.similar_products.length ? groupedResults.similar_products.map((offer, index) => <OfferCard key={offer.product_url || index} offer={offer} />) : <p>Nie znaleziono podobnych ani niezweryfikowanych kandydatów.</p>}
            </section>
          </div>}
        </div>
      </section>}
      <footer className="footer">
        <span>SHOPPING AGENT <span className="footer-dot">·</span> PHASE 2A</span>
        <span>WERSJA FRONTENDU: PR #20 · {frontendRevision}</span>
        <span>Twoje zakupy. Twoje decyzje.</span>
      </footer>
    </main>
  );
}
