/** The Lemory lemon mark, inline so it never costs a request. */
export function LemonMark({size = 22, title}: {size?: number; title?: string}) {
  return (
    <svg className="lm-brand-mark" width={size} height={size} viewBox="0 0 64 64" role={title ? 'img' : undefined} aria-hidden={title ? undefined : true}>
      {title ? <title>{title}</title> : null}
      <path
        d="M9.5 39.5c-3.2-3.2-2.9-6.2-.6-8.5C12 19 22 10.5 34.5 9.6c4.3-.3 7.1.4 9.8 1.8 2.7-1.6 5.6-1.4 6.9-.1s1.5 4.2-.1 6.9c1.4 2.7 2.1 5.5 1.8 9.8C52 40.5 43.5 50.5 31.5 53.6c-2.3 2.3-5.3 2.6-8.5-.6-1.6.4-4.3-.2-5.6-1.6-1.6-1.4-2.4-3.6-2.1-5.6-2.3-.3-4.6-1.6-5.8-6.3Z"
        fill="#F5C518"
      />
      <path d="M20 38c2-9 9-16.5 18.5-19" fill="none" stroke="#FFF3B0" strokeWidth="3.2" strokeLinecap="round" />
      <path d="M46 11.5c3.5-6 9.5-7 12.5-6-1 5-5.5 9.5-12.5 6Z" fill="#5E8B3A" />
    </svg>
  );
}
