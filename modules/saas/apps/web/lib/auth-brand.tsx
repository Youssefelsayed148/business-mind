import { BotMark } from "./bot-mark";

/** Business Mind mark and name above the account screens (reset password, invitations, account picker). */
export function AuthBrand() {
  return (
    <div className="auth-brand">
      <span className="auth-brand-mark" aria-hidden="true">
        <BotMark size={26} />
      </span>
      <span className="auth-brand-name">Business Mind</span>
    </div>
  );
}
