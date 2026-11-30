// Brevo transactional e-mail sender for password recovery codes.
// No credentials means "not configured": the protocol answers 503 not-configured.

const BREVO_URL = 'https://api.brevo.com/v3/smtp/email';
const DEFAULT_SENDER_NAME = 'FPV Uhyliant';
const SUBJECT = 'Код відновлення пароля FPV Uhyliant';

export function recoveryText({ callsign, code }) {
  const name = callsign || 'пілоте';
  return [
    `Вітаємо, ${name}!`,
    '',
    `Код для відновлення пароля FPV Uhyliant: ${code}`,
    '',
    'Код діє 15 хвилин і спрацює не більше 5 разів.',
    'Якщо ви не просили відновлення пароля, просто проігноруйте цей лист — пароль не зміниться.',
  ].join('\n');
}

export function createMailer({ apiKey, sender, senderName, fetchImpl = globalThis.fetch } = {}) {
  const configured = Boolean(apiKey && sender);
  return {
    configured,
    async send({ to, callsign, code }) {
      if (!configured) throw new Error('mail: not configured');
      const response = await fetchImpl(BREVO_URL, {
        method: 'POST',
        headers: {
          accept: 'application/json',
          'api-key': apiKey,
          'content-type': 'application/json',
        },
        body: JSON.stringify({
          sender: { email: sender, name: senderName || DEFAULT_SENDER_NAME },
          to: [{ email: to }],
          subject: SUBJECT,
          textContent: recoveryText({ callsign, code }),
        }),
      });
      if (!response.ok) throw new Error('mail: Brevo answered ' + response.status);
      return { ok: true };
    },
  };
}
