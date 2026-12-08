#!/usr/bin/env bash
set -euo pipefail

usage() {
    cat <<EOF
Использование: $0 -o output.md [-s source_dir] [-a] [-e "ext1,ext2,..."] [-x "dir1,dir2,..."]
  -s source_dir   Корневая папка для обхода (по умолчанию текущая)
  -o output.md    Выходной Markdown-файл (обязательно)
  -a              Добавить в существующий файл, а не перезаписать
  -e extensions   Список расширений через запятую (по умолчанию типичные текстовые)
  -x exclude_dirs Список исключаемых папок через запятую (по умолчанию .git, node_modules и др.)
  -h              Показать эту справку
EOF
    exit 1
}

# ---------------------------- Параметры по умолчанию ----------------------------
source_dir="."
output_file=""
append=false
extensions="txt,ps1,py,js,ts,tsx,cs,java,html,css,xml,json,yaml,yml,md,csv,log,ini,cfg,sql,sh,bat,cmd,go,rs,toml"
exclude_dirs=".git,.svn,node_modules,vendor,.idea,.vs,bin,obj,__pycache__"

# ---------------------------- Парсинг аргументов ----------------------------
while getopts "s:o:ae:x:h" opt; do
    case $opt in
        s) source_dir="$OPTARG" ;;
        o) output_file="$OPTARG" ;;
        a) append=true ;;
        e) extensions="$OPTARG" ;;
        x) exclude_dirs="$OPTARG" ;;
        h) usage ;;
        *) usage ;;
    esac
done

if [ -z "$output_file" ]; then
    echo "Ошибка: укажите выходной файл через -o" >&2
    usage
fi

# ---------------------------- Вспомогательные функции ----------------------------
# Получение абсолютного пути (без realpath, только встроенными средствами)
abs_path() {
    local p="$1"
    if [ -d "$p" ]; then
        (cd "$p" && pwd)
    else
        echo "$(cd "$(dirname "$p")" && pwd)/$(basename "$p")"
    fi
}

# Преобразование списков в массивы
IFS=',' read -ra ext_array <<< "$extensions"
IFS=',' read -ra exclude_array <<< "$exclude_dirs"

# Абсолютные пути
source_dir=$(abs_path "$source_dir")
output_file_abs=$(abs_path "$output_file")

# Убедимся, что source_dir заканчивается на / для корректного вычисления относительных путей
[[ "$source_dir" != */ ]] && source_dir="$source_dir/"

# Подготовка выходного файла
if [ "$append" = false ]; then
    > "$output_file_abs"
else
    touch "$output_file_abs"
fi

# ---------------------------- Сборка условий для find ----------------------------
# Исключаемые папки (через -path */dir/* -prune)
find_exclude=()
for dir in "${exclude_array[@]}"; do
    find_exclude+=( -path "*/$dir/*" -prune -o )
done

# ---------------------------- Основной обход ----------------------------
echo "Сбор содержимого из '$source_dir' в '$output_file_abs'..."
count=0

while IFS= read -r -d '' file; do
    # Пропускаем сам выходной файл
    if [ "$(abs_path "$file")" = "$output_file_abs" ]; then
        continue
    fi

    # Проверка расширения
    filename=$(basename "$file")
    ext="${filename##*.}"
    # Файл без расширения — пропускаем
    if [ "$ext" = "$filename" ]; then
        continue
    fi

    found=false
    for e in "${ext_array[@]}"; do
        # Поддержка как с точкой, так и без неё
        if [ ".$ext" = ".$e" ] || [ "$ext" = "$e" ]; then
            found=true
            break
        fi
    done
    if [ "$found" = false ]; then
        continue
    fi

    # Относительный путь
    rel_path="${file#$source_dir}"

    # Язык для блока кода
    case "$ext" in
        ps1|psm1|psd1) lang="powershell" ;;
        py) lang="python" ;;
        js) lang="javascript" ;;
        ts) lang="typescript" ;;
        cs) lang="csharp" ;;
        tsx) lang="typescriptx" ;;
        java) lang="java" ;;
        html|htm) lang="html" ;;
        css) lang="css" ;;
        xml) lang="xml" ;;
        json) lang="json" ;;
        yaml|yml) lang="yaml" ;;
        md) lang="markdown" ;;
        sql) lang="sql" ;;
        sh) lang="bash" ;;
        bat|cmd) lang="batch" ;;
        go) lang="go" ;;
        rs) lang="rust" ;;
        toml) lang="toml" ;;
        *) lang="" ;;
    esac

    # Чтение содержимого (пытаемся читать как UTF-8, fallback — системная локаль)
    if ! content=$(cat "$file" 2>/dev/null); then
        echo "Предупреждение: не удалось прочитать '$rel_path', пропускаем." >&2
        continue
    fi

    # Запись в Markdown
    {
        printf "### %s\n\n" "$rel_path"
        printf '```%s\n' "$lang"
        printf '%s\n' "$content"
        printf '```\n'
    } >> "$output_file_abs"

    count=$((count + 1))
    echo "Добавлен: $rel_path"
done < <(find "$source_dir" \( "${find_exclude[@]}" -false \) -o -type f -print0)

echo "Готово! Обработано файлов: $count"