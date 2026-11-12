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

/** Not sent to a server: it prepares an email in the visitor's own email app, which they then send. */
export function ContactForm({ email }: { email: string }) {
  const [status, setStatus] = useState("");

  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = event.currentTarget;
    if (!form.reportValidity()) {
      setStatus("Please complete the required fields.");
      return;
    }
    const data = new FormData(form);
    const v = (k: string) => String(data.get(k) ?? "").trim();
    if (v("message").length < 10) {
      setStatus("Please add a few more details about your project.");
      return;
    }
    const subject = v("service").startsWith("Partnership") ? "Partnership inquiry" : `Project inquiry: ${v("service")}`;
    const body = `Name: ${v("name")}\nEmail: ${v("email")}\nService: ${v("service")}\nBudget: ${v("budget") || "Not specified"}\n\nProject details:\n${v("message")}`;
    setStatus("Your email app will open with a prepared message. Please press Send there to complete your inquiry.");
    window.location.href = `mailto:${email}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`;
  };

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
      <div className="form-footer">
        <p>Opens your email app with your message ready to send. Nothing is stored on this site. See our <Link href="/privacy">privacy policy</Link>.</p>
        <button type="submit" className="button button-primary">Prepare email <span aria-hidden="true">↗</span></button>
      </div>
      <p className="form-status" role="status" aria-live="polite">{status}</p>
    </form>
  );
}
