import pygame
from yacine_sprite import YacineSprite

pygame.init()
WIDTH, HEIGHT = 800, 600
screen = pygame.display.set_mode((WIDTH, HEIGHT))
pygame.display.set_caption("Test Yacine Sprites")
clock = pygame.time.Clock()

# Lazem yet-creya BA3D pygame.display.set_mode()
yacine = YacineSprite(WIDTH // 2, HEIGHT // 2, target_height=110)

running = True
while running:
    dt = clock.tick(60) / 1000.0
    for event in pygame.event.get():
        if event.type == pygame.QUIT:
            running = False

    keys = pygame.key.get_pressed()
    dx = 0
    dy = 0
    if keys[pygame.K_RIGHT] or keys[pygame.K_d]:
        dx += 1
    if keys[pygame.K_LEFT] or keys[pygame.K_a] or keys[pygame.K_q]:
        dx -= 1
    if keys[pygame.K_DOWN] or keys[pygame.K_s]:
        dy += 1
    if keys[pygame.K_UP] or keys[pygame.K_w] or keys[pygame.K_z]:
        dy -= 1

    yacine.update(dx, dy, dt)

    yacine.x = max(50, min(WIDTH - 50, yacine.x))
    yacine.y = max(120, min(HEIGHT - 20, yacine.y))

    screen.fill((58, 120, 72))
    yacine.draw(screen)
    pygame.display.flip()

pygame.quit()