"use client";

import Link from "next/link";
import { type FormEvent, useState } from "react";

const SERVICES = [
  "AI & automation",
  "Custom software",
  "Data science & machine learning",
  "Data engineering",
  "Cloud & DevOps",
  "Web & mobile apps",
  "Partnership (agencies & consultants)",
  "Not sure yet",
];
const BUDGETS = ["Under $10k", "$10k–$25k", "$25k–$50k", "$50k–$100k", "$100k+", "Let's discuss"];

type State =
  | { kind: "idle" | "sending" | "sent"; text: string }
  | { kind: "failed"; text: string; mailto: string };

/** Sent to the API (POST /api/v1/public/contact), which emails it to the company's contact address. When that can't
 * send, the visitor gets a link that opens the same message in their own email app instead. */
export function ContactForm({ email }: { email: string }) {
  const [state, setState] = useState<State>({ kind: "idle", text: "" });

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = event.currentTarget;
    if (!form.reportValidity()) {
      setState({ kind: "idle", text: "Please complete the required fields." });
      return;
    }
    const data = new FormData(form);
    const v = (k: string) => String(data.get(k) ?? "").trim();
    if (v("message").length < 10) {
      setState({ kind: "idle", text: "Please add a few more details about your project." });
      return;
    }
    const inquiry = { name: v("name"), email: v("email"), service: v("service"), budget: v("budget"), message: v("message") };
    setState({ kind: "sending", text: "Sending…" });

    let problem = "We couldn't send your message right now.";
    try {
      const res = await fetch("/api/v1/public/contact", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...inquiry, website: v("website") }),
      });
      if (res.ok) {
        form.reset();
        setState({ kind: "sent", text: "Thank you, your message has been sent. We'll reply to the email address you gave us." });
        return;
      }
      if (res.status === 429 || res.status === 422) {
        const body = (await res.json().catch(() => null)) as { detail?: string; errors?: { message: string }[] } | null;
        problem = body?.errors?.[0]?.message ?? body?.detail ?? problem;
      }
    } catch {
      // Offline or the server didn't answer: offer the visitor's email app below.
    }
    const subject = inquiry.service.startsWith("Partnership") ? "Partnership inquiry" : `Project inquiry: ${inquiry.service}`;
    const body = `Name: ${inquiry.name}\nEmail: ${inquiry.email}\nService: ${inquiry.service}\nBudget: ${inquiry.budget || "Not specified"}\n\nProject details:\n${inquiry.message}`;
    setState({
      kind: "failed",
      text: problem,
      mailto: `mailto:${email}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`,
    });
  };

  const sending = state.kind === "sending";
  return (
    <form className="contact-form reveal" id="contact-form" noValidate onSubmit={submit}>
      <div className="form-heading">
        <h3>Tell us about your project</h3>
        <span aria-hidden="true">✳</span>
      </div>
      <div className="form-row">
        <label>Your name <input name="name" type="text" autoComplete="name" required placeholder="Jane Smith" maxLength={120} /></label>
        <label>Work email <input name="email" type="email" autoComplete="email" required placeholder="jane@company.com" maxLength={254} /></label>
      </div>
      <label>What can we help with?
        <select name="service" required defaultValue="">
          <option value="">Select a service</option>
          {SERVICES.map((s) => <option key={s}>{s}</option>)}
        </select>
      </label>
      <label>Estimated project budget
        <select name="budget" defaultValue="">
          <option value="">Select a range (optional)</option>
          {BUDGETS.map((b) => <option key={b}>{b}</option>)}
        </select>
      </label>
      <label>Project details <textarea name="message" required rows={4} minLength={10} maxLength={3000} placeholder="What are you trying to build or improve?" /></label>
      {/* Hidden from people; form-filling bots fill it in, and the server then sends nothing. */}
      <div aria-hidden="true" style={{ position: "absolute", left: "-10000px", width: 1, height: 1, overflow: "hidden" }}>
        <label>Website <input name="website" type="text" tabIndex={-1} autoComplete="off" /></label>
      </div>
      <div className="form-footer">
        <p>Your message is emailed straight to our team at {email}. See our <Link href="/privacy">privacy policy</Link>.</p>
        <button type="submit" className="button button-primary" disabled={sending}>
          {sending ? "Sending…" : "Send message"} <span aria-hidden="true">↗</span>
        </button>
      </div>
      <p className="form-status" role="status" aria-live="polite">
        {state.text}
        {state.kind === "failed" && (
          <>
            {" "}<a href={state.mailto}>Send it from your email app instead</a>, or email us at <a href={`mailto:${email}`}>{email}</a>.
          </>
        )}
      </p>
    </form>
  );
}
