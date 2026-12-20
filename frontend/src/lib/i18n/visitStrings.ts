/**
 * The visit summary offer, its form, and erasing, in the guide's languages.
 *
 * A visitor consents in these words, so each language says the same thing:
 * the summary is for this visit, "keep me posted" is separate and unticked and
 * lets the museum see what they looked at, and erasing removes everything.
 */

import { SUPPORTED_LOCALES, type SupportedLocale } from './locales';

export interface VisitStrings {
  offerTitle: string;
  offerYes: string;
  offerNo: string;
  emailMyVisit: string;
  yourData: string;
  deleteMyData: string;
  promptTitle: string;
  promptBody: string;
  emailLabel: string;
  keepPosted: string;
  promptPrivacy: string;
  send: string;
  close: string;
  sent: string;
  errorEmail: string;
  errorGeneric: string;
  errorRateLimit: string;
  deleteConfirm: string;
  deleteYes: string;
  deleteCancel: string;
  deleted: string;
}

const strings: Record<SupportedLocale, VisitStrings> = {
  en: {
    offerTitle: 'Want a summary of this visit by email?',
    offerYes: 'Email me',
    offerNo: 'No thanks',
    emailMyVisit: 'Email me this visit',
    yourData: 'See my data',
    deleteMyData: 'Delete my data',
    promptTitle: 'Get a summary of this visit',
    promptBody: "When your visit ends, we'll email you the objects you looked at and what the guide told you.",
    emailLabel: 'Your email address',
    keepPosted: "Also keep me posted about things I'm interested in",
    promptPrivacy: 'Unless you tick the box, your address is used for this summary only. If you tick it, the museum can see your address and which objects you looked at or asked about.',
    send: 'Send',
    close: 'Close',
    sent: "Thanks. We'll email your summary when your visit ends.",
    errorEmail: 'Enter a valid email address.',
    errorGeneric: 'Something went wrong. Please try again.',
    errorRateLimit: 'Too many requests. Please try again later.',
    deleteConfirm: "Delete your conversations and everything this museum kept from your visits? This can't be undone.",
    deleteYes: 'Delete',
    deleteCancel: 'Cancel',
    deleted: 'Deleted. Nothing from your visits is kept.',
  },
  es: {
    offerTitle: '¿Quieres un resumen de esta visita por correo?',
    offerYes: 'Envíamelo',
    offerNo: 'No, gracias',
    emailMyVisit: 'Enviarme esta visita por correo',
    yourData: 'Ver mis datos',
    deleteMyData: 'Borrar mis datos',
    promptTitle: 'Recibe un resumen de esta visita',
    promptBody: 'Cuando termine tu visita, te enviaremos por correo las obras que viste y lo que te contó la guía.',
    emailLabel: 'Tu correo electrónico',
    keepPosted: 'Quiero recibir también novedades sobre lo que me interesa',
    promptPrivacy: 'Si no marcas la casilla, tu dirección solo se usa para este resumen. Si la marcas, el museo puede ver tu dirección y qué objetos miraste o por cuáles preguntaste.',
    send: 'Enviar',
    close: 'Cerrar',
    sent: 'Gracias. Te enviaremos el resumen cuando termine tu visita.',
    errorEmail: 'Escribe un correo electrónico válido.',
    errorGeneric: 'Algo salió mal. Inténtalo de nuevo.',
    errorRateLimit: 'Demasiadas solicitudes. Inténtalo más tarde.',
    deleteConfirm: '¿Borrar tus conversaciones y todo lo que este museo guardó de tus visitas? No se puede deshacer.',
    deleteYes: 'Borrar',
    deleteCancel: 'Cancelar',
    deleted: 'Borrado. No se guarda nada de tus visitas.',
  },
  fr: {
    offerTitle: 'Voulez-vous un résumé de cette visite par e-mail ?',
    offerYes: 'Envoyez-le-moi',
    offerNo: 'Non merci',
    emailMyVisit: 'Recevoir cette visite par e-mail',
    yourData: 'Voir mes données',
    deleteMyData: 'Supprimer mes données',
    promptTitle: 'Recevez un résumé de cette visite',
    promptBody: 'À la fin de votre visite, nous vous enverrons par e-mail les œuvres que vous avez vues et ce que le guide vous a dit.',
    emailLabel: 'Votre adresse e-mail',
    keepPosted: "Me tenir aussi informé(e) de ce qui m'intéresse",
    promptPrivacy: "Si vous ne cochez pas la case, votre adresse ne sert qu'à ce résumé. Si vous la cochez, le musée peut voir votre adresse et les objets que vous avez regardés ou au sujet desquels vous avez posé des questions.",
    send: 'Envoyer',
    close: 'Fermer',
    sent: 'Merci. Nous vous enverrons votre résumé à la fin de votre visite.',
    errorEmail: 'Saisissez une adresse e-mail valide.',
    errorGeneric: "Quelque chose s'est mal passé. Veuillez réessayer.",
    errorRateLimit: 'Trop de demandes. Réessayez plus tard.',
    deleteConfirm: 'Supprimer vos conversations et tout ce que ce musée a conservé de vos visites ? Cette action est irréversible.',
    deleteYes: 'Supprimer',
    deleteCancel: 'Annuler',
    deleted: "Supprimé. Rien de vos visites n'est conservé.",
  },
  zh: {
    offerTitle: '想通过电子邮件收到这次参观的总结吗？',
    offerYes: '发给我',
    offerNo: '不用了',
    emailMyVisit: '把这次参观发到我的邮箱',
    yourData: '查看我的数据',
    deleteMyData: '删除我的数据',
    promptTitle: '获取这次参观的总结',
    promptBody: '参观结束后，我们会把你看过的展品和向导告诉你的内容发到你的邮箱。',
    emailLabel: '你的电子邮箱',
    keepPosted: '同时把我感兴趣的内容的最新消息告诉我',
    promptPrivacy: '如果不勾选此项，你的邮箱只用于发送这份总结。如果勾选，本馆可以看到你的邮箱，以及你看过或询问过哪些展品。',
    send: '发送',
    close: '关闭',
    sent: '谢谢。参观结束后我们会把总结发给你。',
    errorEmail: '请输入有效的电子邮箱。',
    errorGeneric: '出了点问题，请重试。',
    errorRateLimit: '请求过多，请稍后再试。',
    deleteConfirm: '删除你的对话，以及本馆保存的你所有的参观记录？此操作无法撤销。',
    deleteYes: '删除',
    deleteCancel: '取消',
    deleted: '已删除。你的参观记录不再保存。',
  },
  ja: {
    offerTitle: '今回の見学のまとめをメールで受け取りますか？',
    offerYes: '受け取る',
    offerNo: '結構です',
    emailMyVisit: '今回の見学をメールで受け取る',
    yourData: 'データを見る',
    deleteMyData: 'データを削除',
    promptTitle: '今回の見学のまとめを受け取る',
    promptBody: '見学が終わったら、ご覧になった作品とガイドがお伝えした内容をメールでお送りします。',
    emailLabel: 'メールアドレス',
    keepPosted: '興味のある情報もお知らせしてほしい',
    promptPrivacy: 'チェックを入れない場合、メールアドレスはこのまとめの送信にのみ使われます。チェックを入れると、館はあなたのメールアドレスと、ご覧になった作品や質問された作品を見ることができます。',
    send: '送信',
    close: '閉じる',
    sent: 'ありがとうございます。見学が終わったらまとめをお送りします。',
    errorEmail: '有効なメールアドレスを入力してください。',
    errorGeneric: '問題が発生しました。もう一度お試しください。',
    errorRateLimit: 'リクエストが多すぎます。しばらくしてからお試しください。',
    deleteConfirm: '会話と、この館が保存している見学の記録をすべて削除しますか？元に戻すことはできません。',
    deleteYes: '削除',
    deleteCancel: 'キャンセル',
    deleted: '削除しました。見学の記録は保存されていません。',
  },
  de: {
    offerTitle: 'Möchten Sie eine Zusammenfassung dieses Besuchs per E-Mail?',
    offerYes: 'Ja, bitte senden',
    offerNo: 'Nein danke',
    emailMyVisit: 'Diesen Besuch per E-Mail erhalten',
    yourData: 'Meine Daten ansehen',
    deleteMyData: 'Meine Daten löschen',
    promptTitle: 'Zusammenfassung dieses Besuchs erhalten',
    promptBody: 'Wenn Ihr Besuch endet, senden wir Ihnen die Objekte, die Sie angesehen haben, und was der Guide Ihnen erzählt hat.',
    emailLabel: 'Ihre E-Mail-Adresse',
    keepPosted: 'Mich auch über Dinge informieren, die mich interessieren',
    promptPrivacy: 'Ohne Häkchen wird Ihre Adresse nur für diese Zusammenfassung verwendet. Mit Häkchen kann das Museum Ihre Adresse sehen und welche Objekte Sie angesehen oder erfragt haben.',
    send: 'Senden',
    close: 'Schließen',
    sent: 'Danke. Wir senden Ihnen die Zusammenfassung, wenn Ihr Besuch endet.',
    errorEmail: 'Geben Sie eine gültige E-Mail-Adresse ein.',
    errorGeneric: 'Etwas ist schiefgelaufen. Bitte versuchen Sie es erneut.',
    errorRateLimit: 'Zu viele Anfragen. Bitte versuchen Sie es später erneut.',
    deleteConfirm: 'Ihre Gespräche und alles, was dieses Museum von Ihren Besuchen gespeichert hat, löschen? Das lässt sich nicht rückgängig machen.',
    deleteYes: 'Löschen',
    deleteCancel: 'Abbrechen',
    deleted: 'Gelöscht. Von Ihren Besuchen wird nichts mehr gespeichert.',
  },
};

export function getVisitStrings(locale: string): VisitStrings {
  const key = (SUPPORTED_LOCALES as readonly string[]).includes(locale)
    ? (locale as SupportedLocale)
    : 'en';
  return strings[key];
}
