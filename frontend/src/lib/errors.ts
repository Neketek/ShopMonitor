import type { LanguageCode } from "../types/api";

const EXACT_UK: Record<string, string> = {
  "Not found": "Запис не знайдено.",
  "Uploaded file is empty": "Завантажений файл порожній.",
  "Uploaded logo file is empty": "Завантажений файл логотипу порожній.",
  "Logo image exceeds 2 MB limit": "Розмір логотипу перевищує ліміт 2 МБ.",
  "Unsupported logo format (PNG, JPEG, WebP, or GIF expected)":
    "Непідтримуваний формат логотипу (очікується PNG, JPEG, WebP або GIF).",
  "Shop logo not found": "Логотип закладу не знайдено.",
  "Stored logo data is corrupted": "Збережені дані логотипу пошкоджено.",
  "Excel file exceeds 15 MB limit": "Розмір Excel-файлу перевищує ліміт 15 МБ.",
  "Excel file exceeds maximum allowed uncompressed size":
    "Розпакований розмір Excel-файлу перевищує допустимий ліміт.",
  "Excel file is empty": "Excel-файл порожній.",
  "Excel file contains no worksheets": "Excel-файл не містить жодного аркуша.",
  "Category not found": "Категорію не знайдено.",
  "Supplier not found": "Постачальника не знайдено.",
  "Package not found": "Упаковку не знайдено.",
  "Package quantity in base units must be greater than zero":
    "Кількість базових одиниць в упаковці має бути більшою за 0.",
  "Cannot reassign package to another item after it has been used in stock movements":
    "Не можна перепризначити упаковку іншому товару після використання в операціях.",
  "Cannot reassign package to another item after it has been used in stock movements or stocktakes":
    "Не можна перепризначити упаковку іншому товару після використання в операціях або переобліках.",
  "Quantity in base units must be greater than zero": "Кількість у базових одиницях має бути більшою за 0.",
  "Quantity must be greater than zero": "Кількість має бути більшою за 0.",
  "Contradictory unit_cost and total_cost provided on receipt line":
    "Ціна за одиницю та загальна сума в рядку приходу суперечать одна одній.",
  "Expense amount must be at least 0.01": "Сума витрати має бути не менше 0.01.",
  "Recipe has sales history. Archive it instead of deleting.":
    "Ця техкарта має історію продажів. Замість видалення перемістіть її в архів.",
  "target_type and target_id must both be set or both omitted":
    "Тип і об’єкт зіставлення мають бути або обидва обрані, або обидва порожні.",
  "Duplicate package in stocktake line": "У рядку переобліку вказано дублікат упаковки.",
  "Provide actual_qty or package_counts / loose_qty":
    "Вкажіть фактичну кількість або кількість упаковок / залишок.",
  "Daily revenue entry not found": "Запис денного виторгу не знайдено.",
  "Expense not found": "Витрату не знайдено.",
  "Item not found": "Позицію складу не знайдено.",
  "Recipe not found": "Техкарту не знайдено.",
  "Mapping not found": "Зіставлення не знайдено.",
  "Target recipe or item not found": "Обрану техкарту або товар не знайдено.",
  "Sales batch not found": "Операцію продажу не знайдено.",
  "Sales batch is already reversed": "Цю операцію продажу вже скасовано.",
  "Stock movement not found": "Операцію руху товару не знайдено.",
  "Movement is already reversed": "Цю операцію вже скасовано.",
  "Only receipt or write-off movements can be reversed individually":
    "Окремо можна скасувати лише прихід або ручне списання.",
  "Only receipt, write-off, or manual adjustment movements can be reversed individually":
    "Окремо можна скасувати лише прихід, ручне списання або ручне редагування залишку.",
  "Stocktake not found": "Переоблік не знайдено.",
  "Stocktake is already reversed": "Цей переоблік вже скасовано.",
  "Duplicate item in stocktake submission": "У переобліку є дублікат товару.",
  "Duplicate ingredient in recipe. Combine quantities on one line.":
    "У рецепті є однакові складові. Об’єднайте їхню кількість в одному рядку.",
  "Item is used in one or more recipes. Remove it from recipes or archive it instead.":
    "Цей товар використовується в рецептах. Приберіть його з техкарт або перемістіть в архів.",
  "Item has stock movement history. Archive it instead of deleting.":
    "Цей товар має історію руху на складі. Замість видалення перемістіть його в архів.",
  "Cannot switch between utility and stock-tracked types after stock movements exist.":
    "Не можна змінювати тип між умовним ресурсом і складським товаром після появи руху на складі.",
  "Cannot switch between utility and stock-tracked types after history, packages, or stock exist.":
    "Не можна змінювати тип між умовним ресурсом і складським товаром після появи історії, упаковок або залишку.",
  "Database is temporarily busy. Please try again in a moment.":
    "База даних тимчасово зайнята. Спробуйте ще раз за мить.",
  "Database backup timed out because another write is in progress. Please try again.":
    "Не вдалося завершити резервне копіювання: триває інший запис у базу даних. Спробуйте ще раз.",
  "POS name must not be blank": "Назва з каси не може бути порожньою.",
  "Invalid date format (expected YYYY-MM-DD)":
    "Некоректний формат дати (очікується РРРР-ММ-ДД).",
  "Invalid date_from (expected YYYY-MM-DD)": "Некоректна початкова дата.",
  "Invalid date_to (expected YYYY-MM-DD)": "Некоректна кінцева дата.",
  "date_from must not be after date_to":
    "Початкова дата не може бути пізніше кінцевої.",
  "Must not be blank": "Поле не може бути порожнім.",
  "Must be a valid calendar date (YYYY-MM-DD)": "Вкажіть коректну календарну дату.",
  "Must be a valid ISO date/time": "Вкажіть коректну дату та час.",
  "Date must be between 1971-01-01 and 2998-12-31":
    "Дата має бути в межах від 1971-01-01 до 2998-12-31.",
  "Dates must be between 1971-01-01 and 2998-12-31":
    "Дати мають бути в межах від 1971-01-01 до 2998-12-31.",
  "Date/time must be between 1971 and 2998":
    "Дата та час мають бути в межах 1971–2998 років.",
  "Date/time is out of supported range": "Дата або час виходять за допустимі межі.",
  "Date is out of supported local timezone range":
    "Дата виходить за допустимі межі часового поясу.",
  "Ingredient quantity must be at least 0.0001.":
    "Кількість інгредієнта має бути не менше 0.0001.",
  "Batch totals overflow valid finite range":
    "Підсумкові суми операції перевищують допустимі межі.",
  "Excel file contains out-of-range numeric values":
    "Excel-файл містить числові значення за межами допустимого діапазону.",
  "Excel file contains out-of-range numeric totals":
    "Підсумкові суми в Excel-файлі перевищують допустимий діапазон.",
  "Validation error": "Помилка перевірки введених даних.",
  "Input should be a finite number": "Введіть коректне скінченне число.",
  "Field required": "Обов’язкове поле не заповнено.",
};

type PatternRule = [RegExp, (...args: string[]) => string];

const PATTERN_UK: PatternRule[] = [
  [
    /^A daily revenue record for (.+) already exists\. Confirm overwrite or update the existing record\.$/,
    (_, dateStr) =>
      `Запис денного виторгу за ${dateStr} вже існує. Підтвердьте перезапис або відредагуйте існуючий запис.`,
  ],
  [
    /^A daily revenue record for (.+) already exists$/,
    (_, dateStr) => `Запис денного виторгу за ${dateStr} вже існує.`,
  ],
  [
    /^(\d+) fiscal receipt\(s\) in this import have already been posted\./,
    (_, count) =>
      `${count} фіскальних чеків із цього файлу вже було проведено раніше. Підтвердьте повторний імпорт або спочатку скасуйте попередній продаж.`,
  ],
  [
    /^Cannot change base unit of '(.+)' because /,
    (_, name) =>
      `Не можна змінити базову одиницю виміру для «${name}», оскільки товар уже використовується в рецептах, упаковках, залишках або історії операцій.`,
  ],
  [
    /^Cannot edit stock of archived item '(.+)'\. Restore it first\.$/,
    (_, name) =>
      `Не можна редагувати залишок архівного товару «${name}». Спочатку відновіть його.`,
  ],
  [
    /^Category '(.+)' already exists$/,
    (_, name) => `Категорія «${name}» вже існує.`,
  ],
  [
    /^Supplier '(.+)' already exists$/,
    (_, name) => `Постачальник «${name}» вже існує.`,
  ],
  [
    /^Package '(.+)' already exists for this item$/,
    (_, name) => `Упаковка «${name}» вже існує для цього товару.`,
  ],
  [
    /^Package '(.+)' does not belong to the selected item$/,
    (_, name) => `Упаковка «${name}» не належить до обраного товару.`,
  ],
  [
    /^Cannot create package for non-stock utility item '(.+)'$/,
    (_, name) => `Для умовного ресурсу «${name}» не можна створювати упаковки.`,
  ],
  [/^Package \d+ not found$/, () => "Обрану упаковку не знайдено."],
  [
    /^An item named '(.+)' already exists$/,
    (_, name) => `Позиція з назвою «${name}» вже існує.`,
  ],
  [
    /^A recipe named '(.+)' already exists$/,
    (_, name) => `Техкарта з назвою «${name}» вже існує.`,
  ],
  [
    /^Item '(.+)' is archived\. Restore it before receiving stock\.$/,
    (_, name) => `Товар «${name}» в архіві. Відновіть його перед оформленням приходу.`,
  ],
  [
    /^Item '(.+)' is archived\. Restore it before writing off stock\.$/,
    (_, name) => `Товар «${name}» в архіві. Відновіть його перед списанням.`,
  ],
  [
    /^Item '(.+)' is archived\. Restore it before running a stocktake\.$/,
    (_, name) => `Товар «${name}» в архіві. Відновіть його перед переобліком.`,
  ],
  [
    /^Cannot receive physical stock for utility item '(.+)'\./,
    (_, name) =>
      `Для умовного ресурсу «${name}» не ведеться прихід на склад. Змінюйте його вартість у картці товару.`,
  ],
  [
    /^Cannot write off non-stock utility item '(.+)'\.$/,
    (_, name) => `Умовний ресурс «${name}» не підлягає списанню зі складу.`,
  ],
  [
    /^Cannot run physical stocktake on non-stock utility item '(.+)'$/,
    (_, name) => `Для умовного ресурсу «${name}» не проводиться фізичний переоблік.`,
  ],
  [
    /^Could not read Excel file/,
    () => "Не вдалося прочитати Excel-файл (очікується коректний файл .xlsx).",
  ],
  [
    /^Invalid mapping on row '(.+)':/,
    (_, name) => `Некоректне зіставлення для рядка «${name}».`,
  ],
  [/^Ingredient item\(s\) not found/, () => "Один або кілька інгредієнтів не знайдено на складі."],
  [/^Category \d+ not found$/, () => "Обрану категорію не знайдено."],
  [/^Supplier \d+ not found$/, () => "Обраного постачальника не знайдено."],
  [/^Item \d+ not found$/, () => "Обрану позицію складу не знайдено."],
  [/^Recipe \d+ not found$/, () => "Обрану техкарту не знайдено."],
  [/Input should be greater than 0/, () => "Значення має бути більшим за 0."],
  [
    /Input should be greater than or equal to 0/,
    () => "Значення не може бути від’ємним.",
  ],
  [
    /String should have at least 1 character/,
    () => "Обов’язкове текстове поле не може бути порожнім.",
  ],
  [
    /String should have at most (\d+) characters?/,
    (_, max) => `Текстове поле занадто довге (максимум ${max} символів).`,
  ],
  [
    /List should have at least (\d+) items?/,
    (_, min) => `Потрібно додати щонайменше ${min} позицію.`,
  ],
  [
    /List should have at most (\d+) items?/,
    (_, max) => `Перевищено максимальну кількість позицій (${max}).`,
  ],
  [
    /Input should be less than or equal to/,
    () => "Введене число перевищує допустимий ліміт.",
  ],
  [
    /^Cannot record backdated stocktake for '(.+)':/,
    (_, name) => `Не можна провести переоблік заднім числом для «${name}»: після цієї дати вже є новіші операції.`,
  ],
  [
    /^Cannot reverse stocktake #(\d+) because a newer stocktake \(#(\d+)\)/,
    (_, id, newer) =>
      `Не можна скасувати переоблік #${id}, оскільки для цих товарів уже є новіший переоблік (#${newer}). Спочатку скасуйте #${newer}.`,
  ],
  [
    /^Cannot reverse stocktake #(\d+): item '(.+)' was manually adjusted after this stocktake\.$/,
    (_, id, name) =>
      `Не можна скасувати переоблік #${id}: залишок товару «${name}» було змінено вручну після цього переобліку.`,
  ],
  [
    /^Cannot record movement for '(.+)' before existing stocktake #(\d+)\./,
    (_, name, stId) =>
      `Не можна провести операцію для «${name}» датою раніше існуючого переобліку #${stId}. Спочатку скасуйте новіший переоблік.`,
  ],
  [
    /^Cannot record movement for '(.+)' before manual stock adjustment #(\d+)\./,
    (_, name, mvId) =>
      `Не можна провести операцію для «${name}» датою раніше ручного коригування залишку #${mvId}. Спочатку скасуйте новіше коригування.`,
  ],
  [
    /^Cannot reverse movement for '(.+)' from before manual stock adjustment #(\d+)\./,
    (_, name, mvId) =>
      `Не можна скасувати операцію для «${name}», проведену до ручного коригування залишку #${mvId}. Спочатку скасуйте новіше коригування.`,
  ],
  [
    /^Cannot reverse movement for '(.+)' from before stocktake #(\d+)\./,
    (_, name, stId) =>
      `Не можна скасувати операцію для «${name}», проведену до переобліку #${stId}. Спочатку скасуйте новіший переоблік.`,
  ],
  [
    /^Quantity on row '(.+)' must be greater than zero$/,
    (_, name) => `Кількість у рядку «${name}» має бути більшою за 0.`,
  ],
  [
    /^Invalid line total on row '(.+)'$/,
    (_, name) => `Некоректна сума у рядку «${name}».`,
  ],
  [
    /^Line total exceeds quantity × unit price on row '(.+)'$/,
    (_, name) => `Сума у рядку «${name}» перевищує добуток кількості на ціну.`,
  ],
  [
    /^(?:COGS|Quantity\/COGS) overflow on row '(.+)'$/,
    (_, name) => `Значення у рядку «${name}» перевищують допустимі межі.`,
  ],
  [
    /^Contradictory actual_qty and package_counts for '(.+)'$/,
    (_, name) => `Фактична кількість та кількість упаковок для «${name}» суперечать одна одній.`,
  ],
  [
    /^Contradictory actual_qty and loose_qty for '(.+)'$/,
    (_, name) => `Фактична кількість та розсипний залишок для «${name}» суперечать одне одному.`,
  ],
  [
    /^Invalid counted quantity for '(.+)'$/,
    (_, name) => `Некоректна порахована кількість для «${name}».`,
  ],
  [
    /^Discrepancy value overflow for '(.+)'$/,
    (_, name) => `Сума розбіжності для «${name}» перевищує допустимі межі.`,
  ],
  [
    /^Invalid expense category '(.+)'$/,
    (_, cat) => `Некоректна категорія витрат «${cat}».`,
  ],
  [
    /^(.+) is out of valid finite range$/,
    () => "Введене число виходить за межі допустимого діапазону.",
  ],
  [
    /^Item '(.+)' is archived\. Restore it before recording sales\.$/,
    (_, name) => `Товар «${name}» в архіві. Відновіть його перед проведенням продажу.`,
  ],
  [
    /^Recipe '(.+)' is archived\. Restore it before recording sales\.$/,
    (_, name) => `Техкарта «${name}» в архіві. Відновіть її перед проведенням продажу.`,
  ],
  [
    /^Excel file exceeds maximum allowed row count \((\d+)\)$/,
    (_, max) => `Excel-файл перевищує максимальну кількість рядків (${max}).`,
  ],
  [
    /^Excel file exceeds maximum (?:allowed |aggregated )?(?:line items|unique product lines) \((\d+)\)$/,
    (_, max) => `Excel-файл перевищує максимальну кількість позицій (${max}).`,
  ],
  [
    /^Excel file exceeds maximum (?:allowed |unique )?fiscal receipts \((\d+)\)$/,
    (_, max) => `Excel-файл перевищує максимальну кількість фіскальних чеків (${max}).`,
  ],
  [
    /^Ingredient '(.+)' in recipe '(.+)' is archived\./,
    (_, ing, rec) =>
      `Інгредієнт «${ing}» у техкарті «${rec}» в архіві. Відновіть його або приберіть із рецепта перед проведенням продажу.`,
  ],
  [
    /^Ingredient '(.+)' is archived\./,
    (_, name) => `Інгредієнт «${name}» в архіві. Відновіть його перед додаванням до рецепта.`,
  ],
  [
    /^Input should be a valid number\b/,
    () => "Введіть коректне число.",
  ],
  [
    /^Input should be a valid integer\b/,
    () => "Введіть коректне ціле число.",
  ],
  [
    /^Target '(.+)' is archived\./,
    (_, name) => `Обрана позиція «${name}» в архіві. Спочатку відновіть її.`,
  ],
  [
    /^Item '(.+)' is archived\. Restore it before managing packages\.$/,
    (_, name) => `Товар «${name}» в архіві. Відновіть його перед роботою з упаковками.`,
  ],
  [/^Invalid time value$/i, () => "Вкажіть коректну дату та час."],
  [/Value error,\s*(.+)$/, (_, inner) => localizeErrorMessage(inner, "uk")],
  [/Failed to fetch|NetworkError|Load failed/i, () => "Не вдалося з’єднатися із сервером."],
  [/^Request failed \((\d+)\)$/, (_, code) => `Помилка запиту (код ${code}).`],
  [/^Import failed \((\d+)\)$/, (_, code) => `Помилка імпорту (код ${code}).`],
];

export function localizeErrorMessage(raw: string, lang: LanguageCode): string {
  const cleaned = raw.trim();
  if (!cleaned) {
    return lang === "uk" ? "Сталася помилка." : "An error occurred.";
  }

  if (lang !== "uk") {
    // Strip Pydantic's "Value error, " prefix in English too for cleaner UI popups
    const stripped = cleaned.replace(/^Value error,\s*/i, "");
    if (/Failed to fetch|NetworkError|Load failed/i.test(stripped)) {
      return "Could not connect to the server.";
    }
    return stripped;
  }

  if (EXACT_UK[cleaned]) {
    return EXACT_UK[cleaned];
  }

  for (const [regex, formatter] of PATTERN_UK) {
    const match = cleaned.match(regex);
    if (match) {
      return formatter(...match);
    }
  }

  return cleaned;
}
