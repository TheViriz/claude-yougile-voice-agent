# Запуск на VPS круглосуточно

Этот установщик рассчитан на свежий Ubuntu Server 24.04 x86_64 с systemd, SSH и sudo. Для одного пользователя ориентир — 2 vCPU, 4 ГБ ОЗУ и 20 ГБ диска. При небольшом бюджете можно попробовать 2 ГБ и WHISPER_MODEL=tiny. Модель base работает на CPU. Ollama по умолчанию отключена. Входящие порты для Telegram открывать не нужно. Нужен исходящий HTTPS к GitHub, PyPI, Hugging Face, Telegram и YouGile, а также доступ к зеркалам Ubuntu.

## Установка

1. Проверьте локально /tasks и голосовое сообщение, затем остановите локального бота через Ctrl+C. Один токен должен обслуживать один процесс. После переноса не запускайте run.cmd с тем же токеном.
2. В PowerShell замените ubuntu на имя SSH-пользователя хостинга, а IP_СЕРВЕРА на адрес VPS. При первом подключении сравните отпечаток SSH с данными хостинга.

       cd F:\claude-yougile-voice-agent
       scp .\deploy\setup.sh ubuntu@IP_СЕРВЕРА:~/setup.sh
       ssh ubuntu@IP_СЕРВЕРА

3. На сервере выполните

       sed -i 's/\r$//' ~/setup.sh
       sudo bash ~/setup.sh

4. Установщик загрузит проверенную версию 9c65232 из публичного репозитория TheViriz/claude-yougile-voice-agent. В nano перенесите из локального .env значения TELEGRAM_BOT_TOKEN, TELEGRAM_ALLOWED_IDS, YOUGILE_API_KEY и YOUGILE_COLUMN_ID. Оставьте WHISPER_MODEL=base и пустой OLLAMA_MODEL. Сохраните через Ctrl+O, Enter и Ctrl+X. Значения ключей не добавляйте в команды терминала, GitHub или чат.
5. После тестов, проверки YouGile и загрузки Whisper появится статус службы. Проверьте /tasks в Telegram, отправьте «Создай задачу проверка завтра в час дня» и отмените черновик. Закройте SSH через exit и повторите /tasks. Компьютер теперь можно выключить.

## Управление на сервере

    sudo systemctl is-enabled yougile-voice
    sudo systemctl status yougile-voice --no-pager
    sudo journalctl -u yougile-voice -n 50 --no-pager
    sudo nano /opt/yougile-voice/.env
    sudo systemctl restart yougile-voice

Для остановки и отключения автозапуска выполните sudo systemctl disable --now yougile-voice. Чтобы вернуть его, выполните sudo systemctl enable --now yougile-voice.

При ошибке первоначальной настройки исправьте данные и повторите sudo bash ~/setup.sh. Если нужен ID колонки, после сохранения ключа выполните

    cd /opt/yougile-voice
    sudo -H -u ygvoice .venv/bin/python bot.py columns

Если видите Conflict, проверьте остальные запущенные экземпляры бота. При нехватке памяти попробуйте tiny, заново запустите установщик для загрузки модели. Логи смотрите через journalctl. Перезапуск сбрасывает нумерацию задач и черновики. Сами карточки остаются в YouGile.

Установщик создаёт системного пользователя ygvoice и службу yougile-voice.service. Исходники остаются в /opt/yougile-voice, модель хранится в домашнем каталоге /var/lib/ygvoice. Часовой пояс задаётся кодом. Служба запускается при старте ОС и повторяет запуск через 15 секунд после выхода процесса. При отключении самого VPS или интернета бот будет недоступен. Обновления кода автоматически не устанавливаются.
