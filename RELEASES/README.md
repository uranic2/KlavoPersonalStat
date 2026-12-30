# Релизы KlavoPersonalStat

[Последний выпуск](https://github.com/uranic2/KlavoPersonalStat/releases/latest) · [Доступные релизы](https://github.com/uranic2/KlavoPersonalStat/releases) · [Запуски сборки](https://github.com/uranic2/KlavoPersonalStat/actions/workflows/release.yml)

В этой папке хранятся [скрипт сборки](build.py) и описания версий. Архивы и контрольные суммы доступны в GitHub Releases.

## Хранение релизов

GitHub хранит **три последних опубликованных релиза** по дате публикации, включая предварительные выпуски. После успешной сборки или ручной публикации [задача очистки](../.github/workflows/retention.yml) удаляет более старые релизы вместе с приложенными файлами. Черновики, Git-теги и исходный код сохраняются.

Чтобы посмотреть список кандидатов на удаление, выполните `python RELEASES/retention.py` в корне клона с авторизованным GitHub CLI. Без флага `--apply` команда только показывает список.

[Инструкция по переходу на APP с версии 0.1.4](v0.1.5.md)

## Сборка на своём компьютере

В корне проекта выполните `python RELEASES/build.py`. В папке `RELEASES/dist/` появятся `KlavoPersonalStat.zip` и `KlavoPersonalStat.zip.sha256`. Эти файлы исключены из Git. В ZIP попадают только файлы приложения из списка `FILES`. При добавлении нового модуля или ресурса обновите этот список.

## Публикация на GitHub

1. При необходимости добавьте описание в `RELEASES/vX.Y.Z.md`. Если файла описания нет, GitHub сформирует примечания автоматически.
2. Закоммитьте изменения. Проверьте номер в [APP/VERSION](../APP/VERSION) после коммита, поскольку Git увеличивает версию при включённом хуке.
3. Из корня проекта в PowerShell отправьте готовый коммит и тег для этой версии.

```powershell
git push origin main
if ($LASTEXITCODE) { throw 'Не удалось отправить main' }
$tag = 'v' + (git show main:APP/VERSION).Trim()
git tag -a $tag main -m "KlavoPersonalStat $tag"
if ($LASTEXITCODE) { throw 'Не удалось создать тег' }
git push origin "refs/tags/$tag"
```

[GitHub Actions](../.github/workflows/release.yml) запускает тесты Python и Node.js для тегов `v*`. Если тесты пройдут и тег совпадёт с версией приложения, появится релиз с архивом и контрольной суммой. Обычная отправка коммитов в `main` не создаёт релиз.

Если запуск завершился ошибкой до публикации, можно повторить его на странице [Publish KlavoPersonalStat](https://github.com/uranic2/KlavoPersonalStat/actions/workflows/release.yml). Выберите **Run workflow**, оставьте ветку `main` и укажите уже отправленный тег. Перемещать тег или увеличивать версию не нужно. Если статус **Queued**, задание ещё ждёт исполнителя GitHub. Повторный запуск в этот момент не ускорит сборку.
