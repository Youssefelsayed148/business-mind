import { redirect } from "next/navigation";

/** The root has no page of its own: sign-in is the front door, and the sign-in
 * screen already forwards people who are signed in to their workspace. */
export default function Home() {
  redirect("/login");
}
