"use client";

import Link from "next/link";
import { Suspense } from "react";
import { REPOSITORIES, VIEWS } from "@/components/choices";
import { useRepository } from "@/components/use-repository";

function Header({ title, repository }: { title: string; repository?: string }) {
  const language = REPOSITORIES.find((each) => each.name === repository)?.language;
  const link = (path: string) => (repository ? `${path}?repo=${repository}` : path);
  return (
    <header className="page-header">
      <Link href={link("/")} className="back" aria-label="Back to the fireplace">
        <svg viewBox="0 0 24 24" width="28" height="28" aria-hidden="true">
          <path d="M20 12H5M11 5l-7 7 7 7" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </Link>
      <h1>{title}</h1>
      {repository && <span className="pill">Repo selected: {repository} ({language})</span>}
      <nav className="steps" aria-label="Steps">
        <ol>
          {VIEWS.map((view) => (
            <li key={view.href}>
              <Link href={link(view.href)} aria-current={view.name === title ? "step" : undefined}>{view.step}</Link>
            </li>
          ))}
        </ol>
      </nav>
    </header>
  );
}

function HeaderWithRepository({ title }: { title: string }) {
  return <Header title={title} repository={useRepository()} />;
}

/** The top of every page except the home page. */
export function PageHeader({ title }: { title: string }) {
  return (
    <Suspense fallback={<Header title={title} />}>
      <HeaderWithRepository title={title} />
    </Suspense>
  );
}
