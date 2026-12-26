import { ArrowLeft, Gamepad2, Languages } from "lucide-react";
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { LanguageProvider, useI18n } from "./i18n";
import { useAccount } from "./hooks/useAccount";
import { useCollections } from "./hooks/useCollections";
import { useDiscovery } from "./hooks/useDiscovery";
import { DATA_MODE } from "./services/runtime";
import { AccountPanel } from "./components/AccountPanel";
import { CollectionsPanel } from "./components/CollectionsPanel";
import { SaveGameMenu } from "./components/SaveGameMenu";
import { QuickGameActions } from "./components/QuickGameActions";
import { createLibraryMemory } from "./lib/libraryView";
import { GameWorkspace } from "./components/GameWorkspace";
import { HomePage } from "./components/HomePage";
import { PatchNotesPage } from "./components/PatchNotesPage";
import { usePage, type AppPage, type WorkspaceView } from "./hooks/usePage";
import { usePlayerLibrary } from "./hooks/usePlayerLibrary";
import { PlayerLibraryPage } from "./components/PlayerLibraryPage";
import { PlayerProfilePage } from "./components/PlayerProfilePage";
import { VibeWorkspace } from "./components/VibeWorkspace";
import { recommendForPlayer, type RecommendationFeed } from "./lib/recommendations";
import { isVibeSentence, vibeLink } from "./lib/vibeSentence";
import type { Game } from "./types";
import "./components/player-pages.css";

export default function App() {
  return <LanguageProvider><GameDiscoveryApp /></LanguageProvider>;
}

function GameDiscoveryApp() {
  const { language, setLanguage, t } = useI18n();
  const { page, question, inReviews, patchAppId } = usePage();
  const pageContent = useRef<HTMLDivElement>(null);
  const previousPage = useRef(page);
  // Before the page's own effects, so that a page can still choose a better place to start.
  useLayoutEffect(() => {
    if (previousPage.current === page) return;
    previousPage.current = page;
    const heading = pageContent.current?.querySelector<HTMLElement>("main h2");
    heading?.setAttribute("tabindex", "-1");
    heading?.focus({ preventScroll: true });
    if (page !== "library") window.scrollTo(0, 0);
  }, [page]);

  return (
    <div className="app-shell">
      <header className="app-header">
        <div className="brand">
          <div className="brand-mark"><Gamepad2 size={22} aria-hidden="true" /></div>
          <div><h1>Game Discovery <span>Lens</span></h1><p>{t("Discover games. Read the signals.", "发现游戏，读懂信号")}</p></div>
        </div>
        <div className="runtime-info">
          <div className="language-switch" role="group" aria-label={t("Interface language", "界面语言")}>
            <Languages size={16} aria-hidden="true" />
            <button type="button" lang="zh-CN" aria-label="中文" aria-pressed={language === "zh"} onClick={() => setLanguage("zh")}>中文</button>
            <button type="button" lang="en" aria-label="English" aria-pressed={language === "en"} onClick={() => setLanguage("en")}>EN</button>
          </div>
        </div>
      </header>
      <div ref={pageContent}>
        {page ? <WorkspaceSession key={page === "developer" ? "developer" : "player"} view={page === "developer" ? "developer" : "player"} page={page} question={question} inReviews={inReviews} patchAppId={patchAppId} /> : <HomePage />}
      </div>
    </div>
  );
}

function WorkspaceSession({ view, page, question, inReviews, patchAppId }: { view: WorkspaceView; page: AppPage; question: string; inReviews: boolean; patchAppId?: number }) {
  const { t } = useI18n();
  const account = useAccount();
  const discovery = useDiscovery(view);
  const isDiscovering = page === "player" || page === "vibe" || page === "developer";
  const sessionUserId = DATA_MODE === "demo" ? "demo-user" : account.user?.id ?? null;
  const collections = useCollections(discovery.catalog, sessionUserId, account.revision, view === "player" ? "player" : "research", isDiscovering);
  const library = usePlayerLibrary(view === "player" ? sessionUserId : null, account.revision);
  const [recordGameId, setRecordGameId] = useState<number | null>(null);
  const [pendingSaveGameId, setPendingSaveGameId] = useState<number | null>(null);
  const [resumeSaveGameId, setResumeSaveGameId] = useState<number | null>(null);
  const [loginRequest, setLoginRequest] = useState(0);
  const [openedGame, setOpenedGame] = useState(false);
  const [browseSelection, setBrowseSelection] = useState<{ id: number | null; feed: RecommendationFeed; scope: string; records: typeof library.records; preferences: typeof library.preferences; keepVisible?: boolean } | null>(null);
  const sessionKey = `${sessionUserId ?? "anonymous"}:${account.revision}`;
  const libraryMemory = useRef({ scope: sessionKey, value: createLibraryMemory() });
  if (libraryMemory.current.scope !== sessionKey) libraryMemory.current = { scope: sessionKey, value: createLibraryMemory() };
  const recommendationsLoading = view === "player" && (account.status === "checking"
    || !!sessionUserId && (library.loading || collections.loading));
  const recommendationsError = !!sessionUserId && !!(library.error || collections.error);
  const recommendations = useMemo(() => recommendForPlayer(discovery.catalog,
    sessionUserId && library.loaded && !recommendationsLoading && !recommendationsError
      ? { records: library.records, preferences: library.preferences, collections: collections.collections, saved: collections.savedGamesByCollection }
      : undefined), [discovery.catalog, sessionUserId, library.loaded, library.records, library.preferences,
        collections.collections, collections.savedGamesByCollection, recommendationsLoading, recommendationsError]);
  const browseGames = recommendationsLoading ? [] : recommendations.items.map((item) => item.game);
  const browseSelectedId = !recommendationsLoading && browseSelection?.scope === sessionKey
    && (browseSelection.keepVisible || browseSelection.feed === recommendations || (browseSelection.records === library.records && browseSelection.preferences === library.preferences) || browseGames.some((game) => game.id === browseSelection.id))
    ? browseSelection.id : browseGames[0]?.id ?? null;
  function runPlayerSearch(text = discovery.query, fromReviews = false) {
    const sentence = text.trim();
    // A link may ask for "Like This War of Mine", which only reads as a comparison because of the link.
    if (page === "vibe" && sentence === question) window.location.hash = vibeLink(sentence, inReviews);
    else if (isVibeSentence(sentence)) window.location.hash = vibeLink(sentence);
    else if (fromReviews) window.location.hash = vibeLink(sentence, true);
    else if (page !== "vibe") return discovery.runSearch(text);
    else searchCatalog(text);
    return Promise.resolve();
  }
  function searchCatalog(text: string) {
    // Leaving the page restores the search in the address, so the new one has to start after that.
    window.addEventListener("hashchange", () => { discovery.setQuery(text); void discovery.runSearch(text); }, { once: true });
    window.location.hash = "#player";
  }
  const playerDiscovery = {
    ...discovery, runSearch: runPlayerSearch, resetBrowse: () => { setBrowseSelection(null); discovery.resetBrowse(); },
  };
  const visibleDiscovery = view !== "player" ? discovery : discovery.isBrowsing ? {
    ...playerDiscovery, filteredGames: browseGames, selectedId: browseSelectedId,
    selectedPreview: discovery.catalog.find((game) => game.id === browseSelectedId),
    selectGame: (id: number | null) => setBrowseSelection({ id, feed: recommendations, scope: sessionKey, records: library.records, preferences: library.preferences }),
  } : playerDiscovery;

  useEffect(() => {
    if (page !== "library") setRecordGameId(null);
    if (page !== "vibe") setOpenedGame(false);
    if (!isDiscovering) {
      setPendingSaveGameId(null);
      setResumeSaveGameId(null);
    }
  }, [page, isDiscovering]);
  useEffect(() => {
    if (pendingSaveGameId === null || !sessionUserId || recommendationsLoading || collections.loading || recommendationsError) return;
    // Keep the requested game selected even when signing in changes the recommendation feed.
    if (view === "player" && discovery.isBrowsing) {
      setBrowseSelection({ id: pendingSaveGameId, feed: recommendations, scope: sessionKey, records: library.records, preferences: library.preferences });
    } else if (page !== "vibe") discovery.selectGame(pendingSaveGameId);
    setResumeSaveGameId(pendingSaveGameId);
    setPendingSaveGameId(null);
  }, [pendingSaveGameId, sessionUserId, recommendationsLoading, collections.loading, recommendationsError,
    view, page, discovery.isBrowsing, discovery.selectGame, recommendations, sessionKey, library.records, library.preferences]);
  const accountPanel = <AccountPanel account={account}
    compact={page === "library" || page === "profile"}
    loginRequest={pendingSaveGameId === null && recordGameId === null ? 0 : loginRequest}
    onCancelSignIn={() => { setPendingSaveGameId(null); setResumeSaveGameId(null); setRecordGameId(null); }} />;
  const openGame = (id: number) => {
    discovery.resetBrowse();
    setBrowseSelection({ id, feed: recommendations, scope: sessionKey, records: library.records, preferences: library.preferences, keepVisible: true });
    setOpenedGame(true);
    window.location.hash = "#player";
  };
  const renderSaveMenu = (game: Game) => <>
    <SaveGameMenu
      key={`${sessionKey}:${game.id}`}
      state={collections}
      sessionUserId={sessionUserId}
      game={game}
      onSignIn={account.status === "checking" ? undefined : () => { setPendingSaveGameId(game.id); setLoginRequest((current) => current + 1); }}
      resumeSave={resumeSaveGameId === game.id}
      onOpen={() => { if (page !== "vibe") visibleDiscovery.selectGame(game.id); setPendingSaveGameId(null); setResumeSaveGameId(null); }}
    />
    {view === "player" && page !== "vibe" && <button type="button" className="small-button" onClick={() => { setRecordGameId(game.id); if (!sessionUserId) setLoginRequest(n => n + 1); window.location.hash = "#player/library"; }}>{t("Track this game", "记录这款游戏")}</button>}
  </>;
  const collectionPanel = <aside className="sidebar" aria-label={t("Your account and collections", "你的账号与收藏")}>
    {DATA_MODE === "api" && accountPanel}
    <CollectionsPanel
      key={sessionKey}
      state={collections}
      sessionUserId={sessionUserId}
      selectedId={page === "vibe" ? null : visibleDiscovery.selectedId}
      onSelectGame={page === "vibe" ? openGame : visibleDiscovery.selectGame}
      view={view}
    />
  </aside>;

  return <>
      <nav className="workspace-navigation" aria-label={t("Page navigation", "页面导航")}>
        <a href="#home"><ArrowLeft size={15} aria-hidden="true" />{t("Home", "首页")}</a>
        <span aria-hidden="true">/</span>
        <span aria-current="page">{view === "developer" ? t("Developer research", "开发者研究") : t("Player discovery", "玩家探索")}</span>
        {view === "player" && <div className="player-navigation">
          <a href="#player" aria-current={isDiscovering ? "page" : undefined}>{t("Discover", "发现游戏")}</a>
          <a href="#player/patches" aria-current={page === "patches" ? "page" : undefined}>{t("Updates", "版本情报")}</a>
          <a href="#player/library" onClick={() => setRecordGameId(null)} aria-current={page === "library" ? "page" : undefined}>{t("My games", "我的游戏库")}</a>
          <a href="#player/profile" aria-current={page === "profile" ? "page" : undefined}>{t("My taste", "玩家画像")}</a>
        </div>}
      </nav>
      {page === "patches" ? <PatchNotesPage question={question} appId={patchAppId} /> : (page === "library" || page === "profile") ? <div key={sessionKey}>
        {DATA_MODE === "api" && <div className="player-account">{accountPanel}</div>}
        {page === "library" ? <PlayerLibraryPage catalog={discovery.catalog} catalogLoading={discovery.catalogLoading} catalogError={discovery.catalogError} retryCatalog={discovery.retryCatalog} library={library} collections={collections} userId={sessionUserId} startGameId={recordGameId} onStartConsumed={() => setRecordGameId(null)} memory={libraryMemory.current.value} />
          : <PlayerProfilePage catalog={discovery.catalog} catalogLoading={discovery.catalogLoading} catalogError={discovery.catalogError} retryCatalog={discovery.retryCatalog} library={library} collections={collections} userId={sessionUserId} />}
      </div> : page === "vibe" ? <VibeWorkspace question={question} inReviews={inReviews} catalog={discovery.catalog} renderSaveMenu={renderSaveMenu} collectionPanel={collectionPanel}
        onSearch={runPlayerSearch} onSearchCatalog={searchCatalog} onOpenGame={openGame}
        onReturn={() => { playerDiscovery.resetBrowse(); window.location.hash = "#player"; }} />
      : <GameWorkspace
        discovery={visibleDiscovery}
        recommendations={recommendations}
        recommendationsLoading={recommendationsLoading}
        recommendationsError={recommendationsError}
        retryRecommendations={() => { library.retry(); collections.retry(); }}
        renderQuickActions={view === "player" && sessionUserId ? (game) => <QuickGameActions key={`${sessionKey}:${game.id}`} gameId={game.id} library={library}
          onAction={() => { if (discovery.isBrowsing) setBrowseSelection({ id: game.id, feed: recommendations, scope: sessionKey, records: library.records, preferences: library.preferences, keepVisible: true }); }} /> : undefined}
        renderSaveMenu={renderSaveMenu}
        collectionPanel={collectionPanel}
        startAtGame={openedGame}
      />}
  </>;
}
