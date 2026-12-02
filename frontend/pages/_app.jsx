import { setNonce } from "get-nonce";
import "../src/theme.css";
import "../src/mobile.css";
import Head from "next/head";

if (typeof document !== "undefined") setNonce(document.querySelector('meta[name="style-nonce"]')?.content);

export default function App({ Component, pageProps }) {
  return <>
    <Head>
      <title>Aurel</title>
      <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover" />
      <meta name="theme-color" content="#f9f7f3" />
      <meta name="apple-mobile-web-app-title" content="Aurel" />
      <link rel="apple-touch-icon" href="/apple-touch-icon.png?v=brass" />
      <link rel="icon" href="/icon.svg?v=brass" />
    </Head>
    <Component {...pageProps} />
  </>;
}
