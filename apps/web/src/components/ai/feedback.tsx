"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ThumbsDown, ThumbsUp } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/input";
import { api, ApiError } from "@/lib/api";
import type { AiRating } from "@/lib/types";
import { cn } from "@/lib/utils";

type Feature = "company_brief" | "group_brief" | "watchlist_explain" | "ask";

/** Thumbs up or down on one AI answer, with an optional note on what was wrong. Settings → AI shows the totals. */
export function AiFeedback({
  feature,
  subjectId,
  model,
  promptVersion,
  className,
}: {
  feature: Feature;
  subjectId: string;
  model?: string | null;
  promptVersion?: string | null;
  className?: string;
}) {
  const qc = useQueryClient();
  const key = ["ai-feedback", feature, subjectId];
  const mine = useQuery({
    queryKey: key,
    queryFn: () => api.get<AiRating[]>("/ai/feedback/mine", { feature, subject_ids: [subjectId] }),
    staleTime: 5 * 60_000,
  });
  const current = mine.data?.[0];
  const [asking, setAsking] = useState(false);
  const [comment, setComment] = useState("");

  const rate = useMutation({
    mutationFn: (v: { rating: 1 | -1; comment?: string }) =>
      api.put<AiRating>("/ai/feedback", {
        feature,
        subject_id: subjectId,
        rating: v.rating,
        comment: v.comment || null,
        model: model ?? null,
        prompt_version: promptVersion ?? null,
      }),
    onSuccess: (r) => {
      qc.setQueryData(key, [r]);
      setAsking(false);
      if (r.rating < 0) toast.success("Thanks: this helps tune the AI");
    },
    onError: (err) => toast.error(err instanceof ApiError ? err.message : "Could not save the rating"),
  });
  const clear = useMutation({
    mutationFn: () => api.delete(`/ai/feedback?feature=${feature}&subject_id=${subjectId}`),
    onSuccess: () => qc.setQueryData(key, []),
  });

  const busy = rate.isPending || clear.isPending;
  const click = (rating: 1 | -1) => {
    if (current?.rating === rating) return clear.mutate();
    if (rating === 1) return rate.mutate({ rating });
    setComment(current?.comment ?? "");
    setAsking(true);
  };

  return (
    <div className={cn("flex flex-col gap-2 text-xs text-muted-foreground", className)}>
      <div className="flex items-center gap-1">
        <span className="mr-1">Was this useful?</span>
        <button
          type="button"
          aria-label="Useful"
          aria-pressed={current?.rating === 1}
          disabled={busy}
          onClick={() => click(1)}
          className={cn("rounded p-1 hover:bg-muted disabled:opacity-50", current?.rating === 1 && "text-success")}
        >
          <ThumbsUp className="size-3.5" fill={current?.rating === 1 ? "currentColor" : "none"} />
        </button>
        <button
          type="button"
          aria-label="Not useful"
          aria-pressed={current?.rating === -1}
          disabled={busy}
          onClick={() => click(-1)}
          className={cn("rounded p-1 hover:bg-muted disabled:opacity-50", current?.rating === -1 && "text-destructive")}
        >
          <ThumbsDown className="size-3.5" fill={current?.rating === -1 ? "currentColor" : "none"} />
        </button>
      </div>
      {asking && (
        <form
          className="flex max-w-xl flex-col gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            rate.mutate({ rating: -1, comment: comment.trim() });
          }}
        >
          <Textarea
            rows={2}
            maxLength={2000}
            value={comment}
            onChange={(e) => setComment(e.target.value)}
            placeholder="What was wrong or missing? (optional)"
            aria-label="What was wrong or missing"
          />
          <div className="flex gap-2">
            <Button type="submit" size="sm" loading={rate.isPending}>Send</Button>
            <Button type="button" size="sm" variant="ghost" onClick={() => setAsking(false)}>Cancel</Button>
          </div>
        </form>
      )}
    </div>
  );
}
