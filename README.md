# Geass Wallpaper

Interactive ASCII eyes for Windows. The eyes follow the pointer and blink. When another app takes focus, the wallpaper closes its eyes smoothly and pauses rendering until the desktop regains focus.

[Русская инструкция](#установка)

## Install

1. Install [Python for Windows](https://www.python.org/downloads/windows/) with pip and Tcl/Tk.
2. Download [geass.py](https://raw.githubusercontent.com/postm1rage/geass-wallpaper/main/geass.py) and save it in a permanent folder. The script is standalone. Git and a separate wallpaper app are optional.
3. Open PowerShell in that folder and install the dependencies.

```powershell
python -m pip install numpy pillow
```

If Windows recognizes `py` instead of `python`, substitute `py` in these commands. Run `python -m tkinter` to check that Tkinter is available.

## Run

| Command | Result |
| --- | --- |
| `python geass.py` | Preview in a regular window |
| `python geass.py --wallpaper` | Run behind desktop icons using Windows Explorer |
| `python geass.py --render preview.png` | Save a 1920×1080 still image |

In windowed mode, **F11** toggles fullscreen, **Space** blinks, **G** activates the Geass seal, and **Q** or **Esc** closes the window.

### Start at sign-in

Find your interpreter with `python -c "import sys; print(sys.executable)"`. In the same directory, locate `pythonw.exe`. Press **Win + R**, enter `shell:startup`, and create a shortcut with this target, replacing both example paths with your actual paths:

```text
"C:\Path\To\Python\pythonw.exe" "C:\Path\To\geass.py" --wallpaper
```

Double-click the shortcut to start the wallpaper now. To disable startup, delete the shortcut. To stop a running wallpaper, end the Python process whose command line contains `geass.py --wallpaper` in Task Manager. In the **Details** tab, enable the **Command line** column if needed.

If the wallpaper cannot attach to the desktop, try the regular window first and check that Windows Explorer is running. Wallpaper mode depends on the Explorer desktop layer, which can vary by Windows build.

## Установка

1. Установи [Python для Windows](https://www.python.org/downloads/windows/) с pip и Tcl/Tk.
2. Скачай [geass.py](https://raw.githubusercontent.com/postm1rage/geass-wallpaper/main/geass.py) в постоянную папку и открой в ней PowerShell.
3. Выполни `python -m pip install numpy pillow`. Если команда `python` недоступна, попробуй `py`.

```powershell
python geass.py                     # Окно предпросмотра
python geass.py --wallpaper         # Живые обои за значками рабочего стола
python geass.py --render preview.png # Кадр 1920×1080
```

В окне **F11** переключает полноэкранный режим, **Пробел** вызывает моргание, **G** — активация Geass, **Q** или **Esc** — выход.

Для автозапуска открой **Win + R** → `shell:startup` и создай ярлык с параметром `--wallpaper` по образцу выше. Чтобы отключить автозапуск, удали этот ярлык. Чтобы остановить уже запущенные обои, найди в диспетчере задач процесс с командной строкой `geass.py --wallpaper` и заверши его.
