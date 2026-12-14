import { Badge } from "@/components/ui/badge";
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { previewMessage } from "@/lib/automation-message";

const SAMPLE_USER = "mona";

/** What a commenter would see, with an example name. Nothing here is real or sent. */
export function MessagePreview({
  name,
  template,
  keywords,
  link,
  matchType,
}: {
  name: string;
  template: string;
  keywords: string[];
  link: string;
  matchType: string;
}) {
  const keyword = keywords[0] ?? "price";
  const comment = matchType === "exact" ? keyword : `${keyword} please`;
  const message = previewMessage(template, {
    username: SAMPLE_USER,
    keyword: keyword.toLowerCase(),
    link,
    campaign_name: name,
  });
  return (
    <Card data-testid="automation-preview">
      <CardHeader>
        <CardTitle className="flex items-center justify-between gap-2">
          Preview
          <Badge variant="outline">Example</Badge>
        </CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <div>
          <p
            data-slot="preview-label"
            className="m-0 mb-1 text-xs text-muted-foreground"
          >
            Comment on your post
          </p>
          <p
            data-slot="preview-comment"
            className="m-0 rounded-lg border border-border px-3 py-2"
          >
            <strong>{SAMPLE_USER}</strong> <bdi>{comment}</bdi>
          </p>
        </div>
        <div className="flex flex-col items-end">
          <p
            data-slot="preview-label"
            className="m-0 mb-1 text-xs text-muted-foreground"
          >
            Private message they receive
          </p>
          <p
            data-slot="preview-message"
            data-testid="automation-preview-message"
            dir="auto"
            className="m-0 max-w-[90%] rounded-2xl rounded-ee-sm bg-[var(--accent-soft)] px-3 py-2 whitespace-pre-wrap [overflow-wrap:anywhere]"
          >
            {message || "Write a message to see it here."}
          </p>
        </div>
      </CardContent>
    </Card>
  );
}
