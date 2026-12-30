# Релизы KlavoPersonalStat

[Последний выпуск](https://github.com/uranic2/KlavoPersonalStat/releases/latest) · [Все версии](https://github.com/uranic2/KlavoPersonalStat/releases) · [Запуски сборки](https://github.com/uranic2/KlavoPersonalStat/actions/workflows/release.yml)

В этой папке хранятся [скрипт сборки](build.py) и описания версий. Архивы и контрольные суммы доступны в GitHub Releases.

## Выпущенные версии

| Версия | Описание | Файлы |
| --- | --- | --- |
| [v0.1.5](https://github.com/uranic2/KlavoPersonalStat/releases/tag/v0.1.5) | [Первый ZIP-выпуск и переход на APP](v0.1.5.md) | [ZIP](https://github.com/uranic2/KlavoPersonalStat/releases/download/v0.1.5/KlavoPersonalStat.zip) · [SHA-256](https://github.com/uranic2/KlavoPersonalStat/releases/download/v0.1.5/KlavoPersonalStat.zip.sha256) |

## Сборка на своём компьютере

В корне проекта выполните `python RELEASES/build.py`. В папке `RELEASES/dist/` появятся `KlavoPersonalStat.zip` и `KlavoPersonalStat.zip.sha256`. Эти файлы исключены из Git. В ZIP попадают только файлы приложения из списка `FILES`. При добавлении нового модуля или ресурса обновите этот список.

## Публикация на GitHub

1. При необходимости добавьте описание в `RELEASES/vX.Y.Z.md` и обновите таблицу выше. Если файла описания нет, GitHub сформирует примечания автоматически.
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
