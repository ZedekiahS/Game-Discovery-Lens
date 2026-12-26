export type GameSignal = "Strong" | "Watch" | "Risk";
export type SearchSortBy = "name" | "price" | "rating" | "review_count" | "release_year" | "revenue" | "ownership";

export interface Game {
  id: number;
  name: string;
  price: number;
  rating: number;
  reviewCount: number;
  releaseYear: number;
  developer: string;
  publisher: string;
  tags: string[];
  summary: string;
  revenue: number;
  ownership: number;
  contentSource?: { url: string; checkedOn: string; scope: string } | null;
  metricsKind?: "demo" | "unknown";
}

export interface SearchIntent {
  titleQuery: string | null;
  maxPrice: number | null;
  minRating: number;
  hasReviews: boolean;
  tags: string[];
  excludedTags?: string[];
  mode: "player" | "developer";
  sortBy: SearchSortBy | null;
  sortDirection: "asc" | "desc";
  limit: number | null;
  offset: number;
}

export interface SearchResponse {
  intent: SearchIntent;
  games: Game[];
  source: "rules" | "deepseek" | "mock";
}

export type UserRole = "guest" | "player" | "developer" | "admin";

export interface UserProfile {
  id: string;
  email: string | null;
  displayName: string;
  role: UserRole;
  isActive: boolean;
  createdAt: string;
}

export interface AuthSession {
  accessToken: string;
  tokenType: "bearer";
  expiresIn: number;
  user: UserProfile;
}

export interface InsightPanelContent {
  title: string;
  caption: string;
  body: string;
  bullets: string[];
}

export interface GameInsights {
  gameId: number;
  signal: GameSignal;
  reviewIntelligence: InsightPanelContent;
  developerOpportunity: InsightPanelContent;
  playerRecommendation: InsightPanelContent;
  source: "rules" | "deepseek" | "mock";
}

export interface GameCollection {
  id: number;
  userId: string;
  name: string;
  description: string;
  purpose?: CollectionPurpose;
  createdAt: string;
}

export type CollectionPurpose = "unspecified" | "player" | "research";
export type PlayStatus = "want_to_play" | "playing" | "played";
export type GameAffinity = "neutral" | "like" | "dislike";
export interface PlayerGameInput {
  status: PlayStatus | null;
  affinity: GameAffinity;
  notes: string;
}
export interface PlayerGameRecord extends PlayerGameInput {
  gameId: number;
  updatedAt: string;
}
export type PlayerGameUpdate = Partial<Pick<PlayerGameInput, "status" | "affinity">>;
export interface PlayerPreferences {
  preferredTags: string[];
  avoidedTags: string[];
}
export interface PlayerPreferencesSnapshot extends PlayerPreferences {
  version: number;
}

export interface SavedGame {
  id: number;
  userId: string;
  collectionId: number;
  gameId: number;
  createdAt: string;
  game: Game;
}

export interface ShortlistInsights {
  userId: string;
  savedCount: number;
  averagePrice: number | null;
  averageRating: number | null;
  totalVisibleRevenue: number | null;
  topTags: string[];
  strategy: InsightPanelContent;
  source: "rules" | "deepseek" | "mock";
}

export interface VibeGame {
  appId: number;
  name: string;
  nameZh: string | null;
  reviews: number;
}

export interface VibeDirection {
  axis: "dark" | "hard";
  sign: 1 | -1;
}

export interface VibeResult extends VibeGame {
  shared: { key: string; en: string; zh: string }[];
  share: { side: "more" | "less"; game: number; reference: number } | null;
  quotes: string[];
}

export interface VibeSearchResponse {
  reference: VibeGame | null;
  suggestions: VibeGame[];
  direction: VibeDirection | null;
  unrecognized: string | null;
  results: VibeResult[];
  source: ReviewSource;
}

export interface ReviewSource {
  provider: string;
  language: string;
  games: number;
  reviews: number;
  fetchedOn: string;
}

export interface ReviewResult extends VibeGame {
  /** Reviews among the closest matches. */
  mentions: number;
  quotes: { text: string; positive: boolean }[];
}

export interface ReviewSearchResponse {
  /** False until the reviews have been imported on the server. */
  ready: boolean;
  reasonsEnabled?: boolean;
  results: ReviewResult[];
  source: (ReviewSource & { sentences: number }) | null;
}

export interface ReviewReason {
  appId: number;
  reason: string;
  /** Exact review sentences, not positions in a second search's results. */
  sources: string[];
}
