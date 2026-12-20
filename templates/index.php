<?php

declare(strict_types=1);

require_once __DIR__ . '/../app/bootstrap.php';

$news = array_slice(load_content('news'), 0, 3);

render_page('', 'index.html', static function () use ($news): void { ?>
    <section class="hero" style="background: linear-gradient(180deg, rgba(11, 7, 22, 0.35) 0%, rgba(11, 7, 22, 0.6) 55%, rgba(11, 7, 22, 0.94) 100%), url('<?= h(image_url('hero-soundwave-backdrop')) ?>') center / cover no-repeat">
        <h1><?= h(SITE_NAME) ?></h1>
        <p class="tagline"><?= h(SITE_TAGLINE) ?></p>
        <p>Radio LoRa, Donnerstag 00:00–06:00: Blue Dimension und Galaxy Space Night.</p>
        <?= image_tag('logo-wordmark-chrome', 'brand-mark', true, '') ?>
    </section>

    <section>
        <h2>Neueste News</h2>
        <?php foreach ($news as $item): ?>
            <article class="card">
                <p><?= sanitize_html($item['text']) ?></p>
            </article>
        <?php endforeach; ?>
        <p><a href="news.html">Alle News</a></p>
    </section>
<?php });
