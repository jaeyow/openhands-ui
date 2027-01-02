"use client";

import Link from "next/link";
import AddProduct from "@/components/AddProduct";

export default function ProductScreen() {
  return (
    <main className="screen">
      <p><Link href="/">← Board</Link></p>
      <h2>Add a Product</h2>
      <p className="meta">
        A Product is a GitHub repository the factory builds features for. Add one you already have, or create a new one.
        Adding a Product never changes the others, and features on different Products can build at the same time.
      </p>
      <AddProduct />
    </main>
  );
}
