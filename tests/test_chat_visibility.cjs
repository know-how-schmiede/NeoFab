// Run with: node --test tests/test_chat_visibility.cjs
// Exercise the actual template script against the browser visibility/event API.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

const template = fs.readFileSync(path.join(__dirname, '../neofab/templates/order_detail.html'), 'utf8');
const start = template.indexOf('(function() {', template.indexOf('{% block scripts %}'));
const script = template.slice(start, template.indexOf('})();', start) + 5)
  .replace(/\{\{ url_for\('order_messages_fragment', order_id=order.id\) \}\}/, '/fragment');

async function harness() {
  const handlers = {};
  const posts = [];
  const intervals = [];
  let intersect;
  let latest = 1;
  let failRead = false;
  const containers = [0, 1].map(() => ({
    visible: false, messageId: 1,
    getClientRects() { return this.visible ? [{}] : []; },
    querySelector() {
      return { dataset: { lastMessageId: String(this.messageId) }, action: '/read',
        elements: { token: { value: `signed-${this.messageId}` } } };
    },
    set innerHTML(value) { this.messageId = Number(value); }
  }));
  const document = {
    visibilityState: 'visible',
    focused: true,
    hasFocus() { return this.focused; },
    querySelectorAll: () => containers,
    addEventListener: (name, callback) => { handlers[name] = callback; }
  };
  const context = {
    document,
    window: { addEventListener: (name, callback) => { handlers[name] = callback; } },
    getComputedStyle: () => ({ visibility: 'visible' }),
    IntersectionObserver: class {
      constructor(callback) { intersect = callback; }
      observe() {}
    },
    setInterval: (callback) => intervals.push(callback),
    fetch: async (url, options) => {
      if (options.method === 'POST') {
        posts.push(JSON.parse(options.body));
        return { ok: !failRead };
      }
      return { ok: true, text: async () => String(latest) };
    }
  };
  vm.runInNewContext(script, context);
  const flush = async () => { for (let i = 0; i < 12; i++) await Promise.resolve(); };
  await flush();
  return {
    posts, document, containers, flush,
    setLatest: (value) => { latest = value; },
    setFailRead: (value) => { failRead = value; },
    event: async (name) => { handlers[name]?.(); await flush(); },
    refresh: async () => { await intervals[0](); await flush(); },
    show: async (index = 0) => {
      containers[index].visible = true;
      intersect([{ target: containers[index], isIntersecting: true }]);
      await flush();
    },
    hide: async (index = 0) => {
      containers[index].visible = false;
      intersect([{ target: containers[index], isIntersecting: false }]);
      await flush();
    }
  };
}

test('opening other order areas or refreshing hidden chats does not mark read', async () => {
  const h = await harness();
  await h.refresh();
  await h.event('shown.bs.tab');
  assert.equal(h.posts.length, 0);
});

test('a visible chat acknowledges the displayed snapshot only once across both panels', async () => {
  const h = await harness();
  await h.show(0);
  await h.show(1);
  await h.refresh();
  assert.deepEqual(h.posts, [{ token: 'signed-1' }]);
});

test('background tabs wait until the document becomes visible', async () => {
  const h = await harness();
  h.document.visibilityState = 'hidden';
  await h.show();
  await h.refresh();
  assert.equal(h.posts.length, 0);
  h.document.visibilityState = 'visible';
  await h.event('visibilitychange');
  assert.deepEqual(h.posts, [{ token: 'signed-1' }]);
});

test('new messages stay unread while closed and are acknowledged on reopening', async () => {
  const h = await harness();
  await h.show();
  await h.hide();
  h.setLatest(2);
  await h.refresh();
  assert.equal(h.posts.length, 1);
  await h.show();
  assert.deepEqual(h.posts, [{ token: 'signed-1' }, { token: 'signed-2' }]);
});

test('an unfocused browser window waits for focus before acknowledging', async () => {
  const h = await harness();
  h.document.focused = false;
  await h.show();
  await h.refresh();
  assert.equal(h.posts.length, 0);
  h.document.focused = true;
  await h.event('focus');
  assert.deepEqual(h.posts, [{ token: 'signed-1' }]);
});

test('refreshing a visible chat acknowledges its new snapshot', async () => {
  const h = await harness();
  await h.show();
  h.setLatest(2);
  await h.refresh();
  assert.deepEqual(h.posts, [{ token: 'signed-1' }, { token: 'signed-2' }]);
});

test('failed read requests retry on the next visible refresh', async () => {
  const h = await harness();
  h.setFailRead(true);
  await h.show();
  h.setFailRead(false);
  await h.refresh();
  assert.deepEqual(h.posts, [{ token: 'signed-1' }, { token: 'signed-1' }]);
  await h.refresh();
  assert.equal(h.posts.length, 2);
});
