"""Genera los iconos de la pestana a partir del logo del gimnasio.

Por que no se usa el logo tal cual
----------------------------------
El oso del logo es casi blanco, asi que sobre la pestana blanca
desaparece, y el texto TOTEM CLIMB GYM a 16 px no se lee: solo
ensucia la silueta.

Por que la T a 16 px y el oso en los demas
------------------------------------------
16 px es el tamano real de la pestana. Ahi las patas del oso se
juntan y queda una mancha. Engrosar la silueta para salvarlas la
convierte en un borron. La T, dibujada con dos rectangulos, cae
sobre la rejilla de pixeles sin difuminarse.

Desde 32 px el oso se lee bien, y es el que identifica al gimnasio,
asi que manda en todo lo demas: marcadores, icono del celular,
pestanas en pantallas de mucha densidad.
"""
from PIL import Image, ImageDraw

TURQUESA = (52, 150, 161, 255)       # el del aro del logo
BLANCO = (255, 255, 255, 255)
TOPE_TEXTO = 285                     # por encima de las letras TOTEM

def silueta(ruta):
    orig = Image.open(ruta).convert("RGBA")
    px = orig.load()
    m = Image.new("L", orig.size, 0)
    mp = m.load()
    for y in range(orig.height):
        for x in range(orig.width):
            r, g, b, a = px[x, y]
            if a > 100 and y < TOPE_TEXTO and r > 180 and g > 180 and b > 180:
                mp[x, y] = 255
    return m.crop(m.getbbox())

def disco(s):
    im = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    ImageDraw.Draw(im).ellipse([0, 0, s - 1, s - 1], fill=TURQUESA)
    return im

def con_oso(lado, oso, margen=0.08):
    s = lado * 8
    im = disco(s)
    ancho = int(s * (1 - 2 * margen))
    alto = max(1, round(ancho * oso.height / oso.width))
    m = oso.resize((ancho, alto), Image.LANCZOS)
    im.paste(Image.new("RGBA", m.size, BLANCO),
             ((s - ancho) // 2, (s - alto) // 2), m)
    return im.resize((lado, lado), Image.LANCZOS)

def con_te(lado):
    s = lado * 8
    im = disco(s)
    d = ImageDraw.Draw(im)
    grosor = int(s * 0.17)
    ancho, alto = int(s * 0.52), int(s * 0.56)
    x0, y0 = (s - ancho) // 2, (s - alto) // 2
    d.rectangle([x0, y0, x0 + ancho, y0 + grosor], fill=BLANCO)
    d.rectangle([(s - grosor) // 2, y0, (s + grosor) // 2, y0 + alto],
                fill=BLANCO)
    return im.resize((lado, lado), Image.LANCZOS)

if __name__ == "__main__":
    import sys
    origen, destino = sys.argv[1], sys.argv[2]
    oso = silueta(origen)
    i16 = con_te(16)
    i32, i48 = con_oso(32, oso), con_oso(48, oso)
    # El .ico lleva los tres: el navegador elige el que necesita, y
    # el de 16 es la T.
    i48.save(f"{destino}/favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)],
             append_images=[i16, i32])
    i16.save(f"{destino}/favicon-16.png")
    i32.save(f"{destino}/favicon-32.png")
    con_oso(180, oso).save(f"{destino}/apple-touch-icon.png")
    con_oso(512, oso).save(f"{destino}/icono-512.png")
    print("generados en", destino)
