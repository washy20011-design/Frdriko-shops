# Fedriko Shops — Capacitor Android frontend

Эта папка содержит статический frontend для Android APK. Python backend не запускается: клиент использует Firebase Authentication и Firestore Web SDK, упакованный локально рядом с `www/index.html`. Для чтения каталога и профиля приложению нужен интернет.

## Подготовка Firebase

1. В проекте `fedriko-shops-69a15` включите Firebase Authentication → Email/Password и создайте Firestore Database в Native mode.
2. Опубликуйте правила из [`../firestore.rules`](../firestore.rules).
3. Запустите APK или откройте frontend через HTTP, зарегистрируйте первый аккаунт по Email. В Firebase Console найдите его UID в Authentication и назначьте `users/{UID}.role = "admin"`. Не выдавайте роль администратора по Email на клиенте.
4. Импортируйте каталог: запустите локальный HTTP-сервер из корня репозитория (`python3 -m http.server 8000`), откройте `http://localhost:8000/capacitor-apk/tools/seed-firestore.html` и войдите как администратор. Утилита берёт товары из `capacitor-apk/www/store_data.json`, обновляет только список `products` в `config/store` и `public/store`, сохраняя остальные поля существующих документов. Если документы отсутствуют, создаются начальные документы; пустой список товаров импортировать нельзя.
5. Убедитесь, что в Firebase Authentication → Settings → Authorized domains разрешён домен `localhost`, если тестируете через локальный HTTP-сервер. Capacitor использует локальный origin Android WebView; проверьте его в реальном устройстве после включения Email/Password.

`www/store_data.json` сейчас содержит пять восстановленных карточек из встроенных данных `app.py`; четыре изображения лежат в `www/assets/products/`. Пользователи, заказы и промокоды в seed не добавлялись. Импортёр заменяет только список товаров в Firestore и сохраняет остальные поля существующих документов.

## Сборка

Требуются Node.js 24 и JDK 21:

```sh
npm ci
npx cap sync android
cd android
./gradlew assembleDebug
```

APK появится в `android/app/build/outputs/apk/debug/app-debug.apk`. Workflow **Android APK** выполняет эти шаги на GitHub Actions и публикует APK вместе с исходным ZIP как artifact.

## Безопасность и ограничения client-only варианта

`config/store` доступен только `admin`/`creator`; посетителям открыт только очищенный `public/store`. Пользователь может читать и менять только свой профильный allowlist; `balance`, `rank`, `role` и `blocked` защищены Firestore Rules. Смена роли администратора выполняется только вручную в Firebase Console.

Операции, для которых нельзя доверять коду на устройстве, намеренно отключены: покупки/списание и начисление баланса, активация балансовых промокодов, начисление наград колеса, продажа рангов, платёжные/T-Bank операции, чаты/заказы, уведомления и Fad AI. Для их безопасного включения нужна доверенная Cloud Function или серверный API. Firebase API key и `google-services.json` являются конфигурацией клиентского приложения, а не секретом; service-account JSON, пароли и private keys сюда не добавляйте.
