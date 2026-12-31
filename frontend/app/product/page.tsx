"use client";

import Link from "next/link";
import CreateRepoForm from "@/components/CreateRepoForm";

export default function ProductScreen() {
  return (
    <main className="screen">
      <p><Link href="/">← Board</Link></p>
      <h2>Create a repository</h2>
      <p className="meta">
        Creates a new GitHub repository under the factory&apos;s GitHub account, with a first commit so features can branch
        from it, and makes it the Product. Not possible while features are in progress.
      </p>
      <CreateRepoForm />
    </main>
  );
}
