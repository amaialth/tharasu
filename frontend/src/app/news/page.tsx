"use client";

import { useEffect, useState } from "react";
import { getNewsFeed, getNewsSources, saveNewsSources } from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Loader2, ExternalLink, RefreshCw, Settings2, Plus, Trash2, Zap } from "lucide-react";
import { toast } from "sonner";
import { cn, errorMessage } from "@/lib/utils";
import { PageTitle } from "@/components/layout/PageTitle";
import { Segmented } from "@/components/kit/Segmented";

type Impact = "high" | "medium" | "low";

interface Article {
  source: string;
  source_type: string;
  title: string;
  summary: string;
  url: string;
  published_at: string;
  /** backend/news_impact.py classify. Missing until the backend restarts with it. */
  impact?: { level: Impact; reason: string };
}

/** GET /api/news/ (backend/routers/news.py get_news). */
interface NewsFeed {
  articles: Article[];
}

/** One entry of rss_feeds in backend/news_sources.py (see DEFAULT_RSS_FEEDS). */
interface RssFeed {
  name: string;
  url: string;
  enabled: boolean;
}

/** GET /api/news/sources (backend/news_sources.py get_news_sources_config). */
interface NewsSources {
  rss_feeds: Record<string, RssFeed>;
  yf_queries: string[];
}

// Feed links come from third-party RSS sources, so only render real web links;
// a javascript: or data: URL would run in this page when clicked.
function safeExternalUrl(url: string | undefined): string | undefined {
  if (!url) return undefined;
  try {
    const parsed = new URL(url);
    return parsed.protocol === "http:" || parsed.protocol === "https:" ? parsed.href : undefined;
  } catch {
    return undefined;
  }
}

/** High and medium only: most news moves nothing, and a badge on every row would say nothing. */
function ImpactBadge({ impact }: { impact?: Article["impact"] }) {
  if (!impact || impact.level === "low") return null;
  const high = impact.level === "high";
  return (
    <span className="mt-1 flex flex-wrap items-center gap-2 text-sm">
      <Badge className={high ? "bg-caution text-card" : "border-caution/50 bg-transparent text-caution"}>
        {high && <Zap aria-hidden />}
        {high ? "High impact" : "Medium impact"}
      </Badge>
      <span className="text-muted-foreground">{impact.reason}</span>
    </span>
  );
}

export default function NewsPage() {
  const [articles, setArticles] = useState<Article[]>([]);
  const [loading, setLoading] = useState(true);
  const [show, setShow] = useState<"all" | "high" | "medium">("all");
  const [sources, setSources] = useState<NewsSources | null>(null);
  const [sourcesError, setSourcesError] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState("feed");
  const [saving, setSaving] = useState(false);
  const [newQuery, setNewQuery] = useState("");

  const loadNews = async () => {
    setLoading(true);
    try {
      const data = (await getNewsFeed(20)) as NewsFeed;
      setArticles(data.articles || []);
    } catch {
      toast.error("Failed to load news");
    } finally {
      setLoading(false);
    }
  };

  const loadSources = async () => {
    try {
      const data = (await getNewsSources()) as NewsSources;
      setSources(data);
    } catch (e) {
      setSourcesError(errorMessage(e, "Failed to load news sources"));
    }
  };

  const retryLoadSources = () => {
    setSourcesError(null);
    loadSources();
  };

  useEffect(() => {
    loadNews();
    loadSources();
  }, []);

  const toggleRssFeed = (key: string) => {
    if (!sources) return;
    const updated = { ...sources.rss_feeds };
    updated[key] = { ...updated[key], enabled: !updated[key].enabled };
    setSources({ ...sources, rss_feeds: updated });
  };

  const addRssFeed = () => {
    const name = prompt("Feed name:");
    if (!name) return;
    const url = prompt("RSS URL:");
    if (!url) return;
    const key = name.toLowerCase().replace(/[^a-z0-9]+/g, "_");
    setSources({
      ...sources!,
      rss_feeds: { ...sources!.rss_feeds, [key]: { name, url, enabled: true } },
    });
  };

  const removeRssFeed = (key: string) => {
    if (!confirm("Remove this feed?")) return;
    const updated = { ...sources!.rss_feeds };
    delete updated[key];
    setSources({ ...sources!, rss_feeds: updated });
  };

  const addYfQuery = () => {
    if (!newQuery.trim()) return;
    setSources({
      ...sources!,
      yf_queries: [...(sources!.yf_queries || []), newQuery.trim()],
    });
    setNewQuery("");
  };

  const removeYfQuery = (i: number) => {
    const updated = [...(sources!.yf_queries || [])];
    updated.splice(i, 1);
    setSources({ ...sources!, yf_queries: updated });
  };

  const saveSources = async () => {
    if (!sources) return;
    setSaving(true);
    try {
      await saveNewsSources({ rss_feeds: sources.rss_feeds, yf_queries: sources.yf_queries });
      toast.success("News sources saved");
      loadNews();
    } catch (e) {
      toast.error(errorMessage(e, "Failed to save"));
    } finally {
      setSaving(false);
    }
  };

  const count = (level: Impact) => articles.filter((a) => a.impact?.level === level).length;
  const shown = articles.filter((a) => show === "all" || a.impact?.level === show);

  return (
    <div className="space-y-6 p-4 md:p-6">
      <div className="flex items-start justify-between">
        <div>
          <PageTitle>News Feed</PageTitle>
          <p className="text-sm text-muted-foreground">Aggregated Indian market news from RSS feeds + yfinance</p>
        </div>
        <Button variant="outline" size="sm" onClick={loadNews} disabled={loading}>
          {loading ? <Loader2 className="h-3 w-3 animate-spin mr-1" /> : <RefreshCw className="h-3 w-3 mr-1" />}
          Refresh
        </Button>
      </div>

      <Tabs value={activeTab} onValueChange={setActiveTab}>
        <TabsList>
          <TabsTrigger value="feed">News Feed ({articles.length})</TabsTrigger>
          <TabsTrigger value="sources">
            <Settings2 className="h-3 w-3 mr-1" /> Customize Sources
          </TabsTrigger>
        </TabsList>

        {/* News Feed */}
        <TabsContent value="feed">
          {loading ? (
            <div className="py-20 text-center">
              <Loader2 className="h-6 w-6 animate-spin mx-auto text-muted-foreground" />
              <p className="text-xs text-muted-foreground mt-2">Fetching latest news from all sources...</p>
            </div>
          ) : articles.length === 0 ? (
            <Card>
              <CardContent className="py-10 text-center text-muted-foreground">
                No news available. Try refreshing or enable more sources.
              </CardContent>
            </Card>
          ) : (
            <>
            <div className="mb-3 flex flex-wrap items-center gap-x-4 gap-y-2">
              <Segmented
                label="Impact on prices"
                value={show}
                onChange={setShow}
                options={[
                  { value: "all", label: `All ${articles.length}` },
                  { value: "high", label: `High ${count("high")}` },
                  { value: "medium", label: `Medium ${count("medium")}` },
                ]}
              />
              <p className="text-sm text-muted-foreground">Impact is judged from the headline by fixed rules, not checked against price moves.</p>
            </div>
            {shown.length === 0 && <p className="rounded-lg border bg-card px-4 py-8 text-center text-muted-foreground">No {show} impact news in the last 3 days.</p>}
            <ul key={show} className={cn("divide-y rounded-lg border bg-card", shown.length === 0 && "hidden")}>
              {shown.map((a, i) => (
                <li key={i} className="row-in" style={{ "--i": i } as React.CSSProperties}>
                  <a href={safeExternalUrl(a.url)} target="_blank" rel="noopener noreferrer" className="group block px-4 py-3 hover:bg-muted/60">
                    <span className="flex items-start gap-1.5 font-semibold group-hover:text-primary">
                      {a.title}
                      <ExternalLink className="mt-1 size-3.5 shrink-0 opacity-0 transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100" aria-hidden />
                    </span>
                    <ImpactBadge impact={a.impact} />
                    {a.summary && <span className="mt-0.5 line-clamp-2 max-w-[90ch] text-sm text-muted-foreground">{a.summary}</span>}
                    <span className="mt-1 block text-sm text-muted-foreground">{a.source}{a.published_at && `, ${a.published_at}`}</span>
                  </a>
                </li>
              ))}
            </ul>
            </>
          )}
        </TabsContent>

        {/* Sources */}
        <TabsContent value="sources">
          {!sources && sourcesError ? (
            <div className="py-10 text-center space-y-3">
              <p className="text-sm text-muted-foreground">{sourcesError}</p>
              <Button variant="outline" size="sm" onClick={retryLoadSources}>
                <RefreshCw className="h-3 w-3 mr-1" /> Retry
              </Button>
            </div>
          ) : !sources ? (
            <div className="py-10 text-center"><Loader2 className="h-5 w-5 animate-spin mx-auto" /></div>
          ) : (
            <div className="space-y-4">
              {/* RSS Feeds */}
              <Card>
                <CardHeader className="pb-3">
                  <CardTitle className="text-base flex items-center justify-between">
                    RSS Feeds
                    <Button size="sm" variant="outline" onClick={addRssFeed}>
                      <Plus className="h-3 w-3 mr-1" /> Add Feed
                    </Button>
                  </CardTitle>
                  <p className="text-xs text-muted-foreground">
                    Indian financial news sources. Toggle to enable/disable. Add your own RSS URLs.
                  </p>
                </CardHeader>
                <CardContent className="space-y-2">
                  {Object.entries(sources.rss_feeds).map(([key, info]) => (
                    <div key={key} className="flex items-center justify-between p-3 rounded-lg border">
                      <div className="flex items-center gap-3 flex-1 min-w-0">
                        <input
                          type="checkbox"
                          checked={info.enabled}
                          onChange={() => toggleRssFeed(key)}
                          className="h-4 w-4"
                        />
                        <div className="min-w-0 flex-1">
                          <p className="font-medium text-sm">{info.name}</p>
                          <p className="text-xs text-muted-foreground truncate font-mono">{info.url}</p>
                        </div>
                      </div>
                      <Button size="sm" variant="ghost" onClick={() => removeRssFeed(key)} className="text-loss hover:underline">
                        <Trash2 className="h-3 w-3" />
                      </Button>
                    </div>
                  ))}
                </CardContent>
              </Card>

              {/* yfinance queries */}
              <Card>
                <CardHeader className="pb-3">
                  <CardTitle className="text-base">yfinance Search Queries</CardTitle>
                  <p className="text-xs text-muted-foreground">
                    Queries used to find market news via yfinance. Add Indian-market specific searches here.
                  </p>
                </CardHeader>
                <CardContent className="space-y-2">
                  <div className="flex gap-2">
                    <Input
                      value={newQuery}
                      onChange={(e) => setNewQuery(e.target.value)}
                      placeholder="e.g., NIFTY IT sector outlook"
                      onKeyDown={(e) => e.key === "Enter" && addYfQuery()}
                    />
                    <Button size="sm" onClick={addYfQuery}><Plus className="h-3 w-3 mr-1" /> Add</Button>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    {(sources.yf_queries || []).map((q: string, i: number) => (
                      <Badge key={i} variant="outline" className="text-xs">
                        {q}
                        <button onClick={() => removeYfQuery(i)} className="ml-2 hover:underline">
                          <Trash2 className="h-3 w-3" />
                        </button>
                      </Badge>
                    ))}
                  </div>
                </CardContent>
              </Card>

              <div className="flex justify-end">
                <Button onClick={saveSources} disabled={saving}>
                  {saving ? <Loader2 className="h-3 w-3 animate-spin mr-1" /> : null}
                  Save Changes
                </Button>
              </div>
            </div>
          )}
        </TabsContent>
      </Tabs>
    </div>
  );
}
