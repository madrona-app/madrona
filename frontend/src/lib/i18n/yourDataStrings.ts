/**
 * The page where a visitor sees what a museum keeps from their visits, in the
 * guide's languages. Each says the same: where the list comes from, who can
 * see it, and when it is deleted.
 */

import { SUPPORTED_LOCALES, type SupportedLocale } from './locales';
import type { InterestLabels } from '../visitorInterests';

export interface YourDataStrings extends InterestLabels {
  title: (museum: string) => string;
  /** Stands in for the museum's name when its public site is off. */
  thisMuseum: string;
  intro: string;
  interestsTitle: string;
  interestsFrom: string;
  noInterests: string;
  seenByStaff: string;
  notSeenByStaff: string;
  howLong: (months: number) => string;
  loading: string;
  loadFailed: string;
  nothingKept: string;
  stopEmails: string;
  deleteAll: string;
  deleteConfirm: string;
  cancel: string;
  stopped: string;
  erased: string;
  invalid: string;
  failed: string;
}

const strings: Record<SupportedLocale, YourDataStrings> = {
  en: {
    title: (museum) => `Your data at ${museum}`,
    thisMuseum: 'this museum',
    intro: 'The museum keeps what you looked at, your conversations with the guide, and your email address if you asked for emails. You can delete it all here.',
    interestsTitle: 'What your visits say you like',
    interestsFrom: "This comes from the objects you scanned, opened or asked the guide about. What you write to the guide isn't used.",
    noInterests: 'Nothing yet.',
    seenByStaff: 'You asked to be kept posted, so the museum’s staff can see this list with your email address.',
    notSeenByStaff: 'You haven’t asked to be kept posted, so the museum’s staff can’t see this list.',
    howLong: (months) => `It is deleted after ${months} months without a visit.`,
    loading: 'Loading…',
    loadFailed: 'We couldn’t load what is kept. Please try again later.',
    nothingKept: 'Nothing from your visits is kept.',
    stopEmails: 'Stop emails',
    deleteAll: 'Delete everything',
    deleteConfirm: "This deletes everything the museum keeps from your visits. It can't be undone.",
    cancel: 'Cancel',
    stopped: "Done. You won't get any more emails from the guide.",
    erased: 'Done. Everything from your visits has been deleted.',
    invalid: "This link isn't valid. Open it from your summary email.",
    failed: 'Something went wrong. Please try again.',
    kinds: {
      creator: 'Artists and makers', style_period: 'Styles and periods', subject: 'Subjects',
      creation_place: 'Places', material: 'Materials', exhibition: 'Exhibitions',
    },
    how: { asked: 'asked about', scanned: 'scanned', opened: 'opened' },
  },
  es: {
    title: (museum) => `Tus datos en ${museum}`,
    thisMuseum: 'este museo',
    intro: 'El museo guarda lo que viste, tus conversaciones con la guía y tu correo electrónico si pediste correos. Aquí puedes borrarlo todo.',
    interestsTitle: 'Lo que tus visitas dicen que te gusta',
    interestsFrom: 'Sale de los objetos que escaneaste, abriste o por los que preguntaste a la guía. Lo que escribes a la guía no se usa.',
    noInterests: 'Todavía nada.',
    seenByStaff: 'Pediste recibir novedades, así que el personal del museo puede ver esta lista con tu correo electrónico.',
    notSeenByStaff: 'No has pedido recibir novedades, así que el personal del museo no puede ver esta lista.',
    howLong: (months) => `Se borra tras ${months} meses sin visitas.`,
    loading: 'Cargando…',
    loadFailed: 'No pudimos cargar lo que se guarda. Inténtalo más tarde.',
    nothingKept: 'No se guarda nada de tus visitas.',
    stopEmails: 'No recibir más correos',
    deleteAll: 'Borrar todo',
    deleteConfirm: 'Se borrará todo lo que el museo guarda de tus visitas. No se puede deshacer.',
    cancel: 'Cancelar',
    stopped: 'Listo. No recibirás más correos de la guía.',
    erased: 'Listo. Se ha borrado todo lo de tus visitas.',
    invalid: 'Este enlace no es válido. Ábrelo desde el correo con tu resumen.',
    failed: 'Algo salió mal. Inténtalo de nuevo.',
    kinds: {
      creator: 'Artistas y creadores', style_period: 'Estilos y periodos', subject: 'Temas',
      creation_place: 'Lugares', material: 'Materiales', exhibition: 'Exposiciones',
    },
    how: { asked: 'preguntaste', scanned: 'escaneado', opened: 'abierto' },
  },
  fr: {
    title: (museum) => `Vos données : ${museum}`,
    thisMuseum: 'ce musée',
    intro: "Le musée conserve ce que vous avez regardé, vos conversations avec le guide et votre adresse e-mail si vous avez demandé des e-mails. Vous pouvez tout supprimer ici.",
    interestsTitle: 'Ce que vos visites disent de vos goûts',
    interestsFrom: "Cette liste vient des objets que vous avez scannés, ouverts ou au sujet desquels vous avez interrogé le guide. Ce que vous écrivez au guide n'est pas utilisé.",
    noInterests: "Rien pour l'instant.",
    seenByStaff: "Vous avez demandé à être tenu(e) informé(e) : le personnel du musée peut voir cette liste avec votre adresse e-mail.",
    notSeenByStaff: "Vous n'avez pas demandé à être tenu(e) informé(e) : le personnel du musée ne peut pas voir cette liste.",
    howLong: (months) => `Elle est supprimée après ${months} mois sans visite.`,
    loading: 'Chargement…',
    loadFailed: 'Impossible de charger ce qui est conservé. Réessayez plus tard.',
    nothingKept: "Rien de vos visites n'est conservé.",
    stopEmails: 'Ne plus recevoir d’e-mails',
    deleteAll: 'Tout supprimer',
    deleteConfirm: 'Tout ce que le musée conserve de vos visites sera supprimé. Cette action est irréversible.',
    cancel: 'Annuler',
    stopped: "C'est fait. Vous ne recevrez plus d'e-mails du guide.",
    erased: "C'est fait. Tout ce qui concerne vos visites a été supprimé.",
    invalid: "Ce lien n'est pas valide. Ouvrez-le depuis l'e-mail de votre résumé.",
    failed: "Quelque chose s'est mal passé. Veuillez réessayer.",
    kinds: {
      creator: 'Artistes et créateurs', style_period: 'Styles et périodes', subject: 'Sujets',
      creation_place: 'Lieux', material: 'Matériaux', exhibition: 'Expositions',
    },
    how: { asked: 'question posée', scanned: 'scanné', opened: 'ouvert' },
  },
  zh: {
    title: (museum) => `你在${museum}的数据`,
    thisMuseum: '本馆',
    intro: '本馆会保存你看过的展品、你与向导的对话，以及你要求接收邮件时留下的邮箱。你可以在这里全部删除。',
    interestsTitle: '从参观中看出你喜欢什么',
    interestsFrom: '依据是你扫描、打开或向向导询问过的展品。你写给向导的内容不会被使用。',
    noInterests: '暂时没有。',
    seenByStaff: '你要求接收最新消息，因此本馆工作人员可以看到这份列表和你的邮箱。',
    notSeenByStaff: '你没有要求接收最新消息，因此本馆工作人员看不到这份列表。',
    howLong: (months) => `如果 ${months} 个月没有参观，这份列表会被删除。`,
    loading: '正在加载…',
    loadFailed: '无法加载所保存的内容，请稍后再试。',
    nothingKept: '没有保存任何参观记录。',
    stopEmails: '停止接收邮件',
    deleteAll: '全部删除',
    deleteConfirm: '这会删除本馆保存的你所有的参观记录。此操作无法撤销。',
    cancel: '取消',
    stopped: '已完成。你不会再收到向导的邮件。',
    erased: '已完成。你的参观记录已全部删除。',
    invalid: '此链接无效。请从总结邮件中打开。',
    failed: '出了点问题，请重试。',
    kinds: {
      creator: '艺术家与制作者', style_period: '风格与时期', subject: '主题',
      creation_place: '地点', material: '材料', exhibition: '展览',
    },
    how: { asked: '询问过', scanned: '扫描过', opened: '打开过' },
  },
  ja: {
    title: (museum) => `${museum}が保存しているあなたのデータ`,
    thisMuseum: 'この館',
    intro: 'この館は、ご覧になった作品、ガイドとの会話、メールを希望された場合はメールアドレスを保存しています。ここですべて削除できます。',
    interestsTitle: '見学からわかる、あなたの興味',
    interestsFrom: 'スキャンした作品、開いた作品、ガイドに質問した作品をもとにしています。ガイドに書いた内容は使われません。',
    noInterests: 'まだありません。',
    seenByStaff: 'お知らせを希望されたため、館の職員はこのリストとメールアドレスを見ることができます。',
    notSeenByStaff: 'お知らせを希望されていないため、館の職員はこのリストを見ることができません。',
    howLong: (months) => `${months}か月間見学がないと、このリストは削除されます。`,
    loading: '読み込み中…',
    loadFailed: '保存されている内容を読み込めませんでした。しばらくしてからお試しください。',
    nothingKept: '見学の記録は保存されていません。',
    stopEmails: 'メールを停止',
    deleteAll: 'すべて削除',
    deleteConfirm: 'この館が保存している見学の記録をすべて削除します。元に戻すことはできません。',
    cancel: 'キャンセル',
    stopped: '完了しました。ガイドからのメールは今後届きません。',
    erased: '完了しました。見学の記録をすべて削除しました。',
    invalid: 'このリンクは無効です。まとめのメールから開いてください。',
    failed: '問題が発生しました。もう一度お試しください。',
    kinds: {
      creator: '作家・制作者', style_period: '様式・時代', subject: '主題',
      creation_place: '場所', material: '素材', exhibition: '展覧会',
    },
    how: { asked: '質問', scanned: 'スキャン', opened: '閲覧' },
  },
  de: {
    title: (museum) => `Ihre Daten: ${museum}`,
    thisMuseum: 'dieses Museum',
    intro: 'Das Museum speichert, was Sie angesehen haben, Ihre Gespräche mit dem Guide und Ihre E-Mail-Adresse, falls Sie E-Mails gewünscht haben. Hier können Sie alles löschen.',
    interestsTitle: 'Was Ihre Besuche über Ihre Interessen sagen',
    interestsFrom: 'Grundlage sind die Objekte, die Sie gescannt, geöffnet oder zu denen Sie den Guide befragt haben. Was Sie dem Guide schreiben, wird nicht verwendet.',
    noInterests: 'Noch nichts.',
    seenByStaff: 'Sie möchten informiert werden, daher kann das Museumspersonal diese Liste mit Ihrer E-Mail-Adresse sehen.',
    notSeenByStaff: 'Sie haben nicht darum gebeten, informiert zu werden, daher kann das Museumspersonal diese Liste nicht sehen.',
    howLong: (months) => `Sie wird nach ${months} Monaten ohne Besuch gelöscht.`,
    loading: 'Wird geladen…',
    loadFailed: 'Die gespeicherten Daten konnten nicht geladen werden. Bitte versuchen Sie es später erneut.',
    nothingKept: 'Von Ihren Besuchen ist nichts gespeichert.',
    stopEmails: 'Keine E-Mails mehr',
    deleteAll: 'Alles löschen',
    deleteConfirm: 'Damit wird alles gelöscht, was das Museum von Ihren Besuchen gespeichert hat. Das lässt sich nicht rückgängig machen.',
    cancel: 'Abbrechen',
    stopped: 'Erledigt. Sie erhalten keine E-Mails mehr vom Guide.',
    erased: 'Erledigt. Alles von Ihren Besuchen wurde gelöscht.',
    invalid: 'Dieser Link ist ungültig. Öffnen Sie ihn aus der E-Mail mit Ihrer Zusammenfassung.',
    failed: 'Etwas ist schiefgelaufen. Bitte versuchen Sie es erneut.',
    kinds: {
      creator: 'Künstler und Hersteller', style_period: 'Stile und Epochen', subject: 'Themen',
      creation_place: 'Orte', material: 'Materialien', exhibition: 'Ausstellungen',
    },
    how: { asked: 'gefragt', scanned: 'gescannt', opened: 'geöffnet' },
  },
};

export function getYourDataStrings(locale: string): YourDataStrings {
  const key = (SUPPORTED_LOCALES as readonly string[]).includes(locale)
    ? (locale as SupportedLocale)
    : 'en';
  return strings[key];
}
