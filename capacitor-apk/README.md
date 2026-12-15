# Fedriko Shops — Capacitor Android frontend

Эта папка содержит статический frontend для Android APK. Python backend не запускается: клиент использует Firebase Authentication и Firestore Web SDK, упакованный локально рядом с `www/index.html`. Для чтения каталога и профиля приложению нужен интернет.

## Подготовка Firebase

1. В проекте `fedriko-shops-69a15` включите Firebase Authentication → Email/Password и создайте Firestore Database в Native mode.
2. Опубликуйте правила из [`../firestore.rules`](../firestore.rules).
3. Запустите APK или откройте frontend через HTTP, зарегистрируйте первый аккаунт по Email. В Firebase Console найдите его UID в Authentication и назначьте `users/{UID}.role = "admin"`. Не выдавайте роль администратора по Email на клиенте.
4. Импортируйте каталог: запустите локальный HTTP-сервер из корня репозитория (`python3 -m http.server 8000`), откройте `http://localhost:8000/capacitor-apk/tools/seed-firestore.html` и войдите как администратор. Утилита берёт товары из `capacitor-apk/www/store_data.json`, обновляет список `products` и публичную конфигурацию ручного перевода в `public/store`, сохраняя остальные поля существующих документов. Если документы отсутствуют, создаются начальные документы; пустой список товаров импортировать нельзя.
5. Убедитесь, что в Firebase Authentication → Settings → Authorized domains разрешён домен `localhost`, если тестируете через локальный HTTP-сервер. Capacitor использует локальный origin Android WebView; проверьте его в реальном устройстве после включения Email/Password.

`www/store_data.json` сейчас содержит пять восстановленных карточек из встроенных данных `app.py`; четыре изображения лежат в `www/assets/products/`. Пользователи, заказы и промокоды в seed не добавлялись. Номер для ручного перевода берётся из существующей настройки сайта `app.py:TBANK_PHONE` (`+79879067951`); в Android runtime и импортере он зеркально записан как публичная инструкция. Онлайн-эквайринг не подключается.

## Сборка

Требуются Node.js 24 и JDK 21:

```sh
npm ci
npm run test:firestore-rules
npx cap sync android
cd android
./gradlew assembleDebug
```

`test:firestore-rules` launches the Firestore Emulator Suite with the checked-in `firestore.rules` and checks owner isolation, customer write limits, privileged invoice/payment operations, top-up credits, and staff chat access.

APK появится в `android/app/build/outputs/apk/debug/app-debug.apk`. Workflow **Android APK** выполняет эти шаги на GitHub Actions и публикует APK вместе с исходным ZIP как artifact.

## Безопасность и ограничения client-only варианта

`config/store` доступен только `admin`/`creator`; посетителям открыт только очищенный `public/store`. Пользователь может читать и менять только свой профильный allowlist; `balance`, `rank`, `role` и `blocked` защищены Firestore Rules. Смена роли администратора выполняется только вручную в Firebase Console.

Чаты и заказы используют `chats/{chatId}`, отдельные неизменяемые сообщения в `chats/{chatId}/messages/{messageId}` и `orders/{orderId}`. Клиент может создать только собственный заказ со статусом `discussion` или заявку на пополнение с исходным статусом `awaiting_payment`; после создания выставлять счёт, подтверждать оплату и менять статус могут только `admin`/`creator`. `moderator` и `support` могут читать и обслуживать чаты, но выставлять счёт, подтверждать оплату/пополнение и менять статус заказа могут только `admin`/`creator`. Роль `support` ограничена чатами: она не получает общий доступ к `users` или `orders`. Клиентские сообщения не могут изображать сообщение персонала. Подтверждение перевода и начисление пополнения выполняются только `admin`/`creator`. Чек прикрепляется как PNG/JPEG/WebP до 500 КБ.

Для оплаты заказов и пополнения показывается ручной перевод на номер сайта и просьба приложить чек в чат; отметка «оплачено» и перевод статуса не выставляются клиентом. Балансовая оплата счетов, промокоды с начислением, призы колеса, продажа/покупка званий, массовые действия чата, уведомления и Fad AI остаются отключены, поскольку требуют доверенного backend/Cloud Function. Перед использованием чатов и заказов обязательно опубликуйте актуальный `firestore.rules` в проекте Firebase. Firebase API key и `google-services.json` являются конфигурацией клиентского приложения, а не секретом; service-account JSON, пароли и private keys сюда не добавляйте.
